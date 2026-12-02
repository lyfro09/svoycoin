import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Session:
    id: str
    guild_id: int
    owner_id: int
    kind: str
    stake: int | None
    status: str
    version: int
    state: dict
    result: dict | None
    expires_at: int
    channel_id: int
    message_id: int
    updated_at: int

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None
        values = dict(row)
        try:
            decoded = json.loads(values["state"])
        except json.JSONDecodeError:
            decoded = None
        values["state"] = decoded if isinstance(decoded, dict) else {}
        values["result"] = json.loads(values["result"]) if values["result"] is not None else None
        return cls(**values)


class Storage:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            yield db
        finally:
            db.close()

    def migrate(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
        scripts = sorted(Path(__file__).with_name("migrations").glob("[0-9][0-9][0-9]_*.sql"))
        with self.transaction() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(scripts):
                raise RuntimeError("База создана более новой версией СВОЙcoin.")
            for script in scripts[version:]:
                next_version = int(script.name.split("_", 1)[0])
                if next_version != version + 1:
                    raise RuntimeError(f"Нарушена нумерация миграций: {script.name}")
                statement = ""
                for line in script.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        db.execute(statement)
                        statement = ""
                if statement.strip():
                    raise RuntimeError(f"Незавершённый SQL: {script.name}")
                db.execute(f"PRAGMA user_version = {next_version}")
                version = next_version

    @contextmanager
    def transaction(self):
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def get(db, session_id):
        return Session.from_row(db.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone())

    @staticmethod
    def _values(session):
        values = asdict(session)
        values["state"] = json.dumps(values["state"], ensure_ascii=False)
        if values["result"] is not None:
            values["result"] = json.dumps(values["result"], ensure_ascii=False)
        return values

    def insert(self, db, session):
        db.execute("""INSERT INTO sessions VALUES
                   (:id, :guild_id, :owner_id, :kind, :stake, :status, :version, :state,
                    :result, :expires_at, :channel_id, :message_id, :updated_at)""",
                   self._values(session))

    def save(self, db, session, now):
        values = self._values(session) | {"now": now}
        cursor = db.execute("""UPDATE sessions SET kind=:kind, stake=:stake, status=:status,
                               version=version+1, state=:state, result=:result, expires_at=:expires_at,
                               channel_id=:channel_id, message_id=:message_id, updated_at=:now
                               WHERE id=:id AND guild_id=:guild_id AND version=:version""", values)
        if cursor.rowcount != 1:
            raise RuntimeError("Session changed inside a write transaction")
        session.version += 1
        session.updated_at = now
        return session

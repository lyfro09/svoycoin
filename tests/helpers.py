from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock

from svoycoin.config import Config
from svoycoin.service import Service


class ScriptedRandom:
    def __init__(self):
        self.side = "heads"
        self.number = 0
        self.dealt = ["7H", "QS", "5D", "6C", "8S", "2S"]
        self.draws = 0
        self.lock = Lock()

    def _count(self):
        with self.lock:
            self.draws += 1

    def choice(self, values):
        self._count()
        return self.side

    def randrange(self, stop):
        self._count()
        return self.number

    def sample(self, pool, size):
        self._count()
        return list(pool)[-size:]

    def shuffle(self, deck):
        self._count()
        for card in self.dealt:
            deck.remove(card)
        deck.extend(reversed(self.dealt))


class Fixture:
    def __init__(self, **config):
        self.temp = TemporaryDirectory()
        self.now = 10000
        self.config = replace(Config(db=Path(self.temp.name) / "test.sqlite3"), **config)
        self.rng = ScriptedRandom()
        self.service = self.restart()
        self.message = 300

    def close(self):
        self.temp.cleanup()

    def restart(self):
        self.service = Service(self.config, clock=lambda: self.now, rng=self.rng)
        self.service.storage.migrate()
        return self.service

    def open(self, kind, guild=1, user=2, **kwargs):
        self.message += 1
        return self.service.open(kind, guild, user, 3, self.message, f"slash:{self.message}", **kwargs)

    def act(self, session, action, *values, user=None, guild=None, message=None):
        return self.service.apply(session.id, session.version, action,
                                  guild if guild is not None else session.guild_id,
                                  user if user is not None else session.owner_id,
                                  session.channel_id, message if message is not None else session.message_id,
                                  f"click:{session.id}:{session.version}", values)

    def draft(self, game, stake="100", choice=None, number=None, **kwargs):
        s = self.act(self.open("casino", **kwargs), f"game_{game}")
        if choice:
            s = self.act(s, "choose", choice)
        return self.act(s, "stake", stake, number) if number is not None else self.act(s, "stake", stake)

    def balance(self, user=2, guild=1):
        return self.service.account(guild, user)["balance"]

    def ledger(self, reason):
        with self.service.storage.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM ledger WHERE reason=? ORDER BY rowid", (reason,))]


def race(pool, first, second):
    barrier = Barrier(2)

    def synchronized(call):
        barrier.wait(timeout=5)
        return call()

    left = pool.submit(synchronized, first)
    right = pool.submit(synchronized, second)
    return [left, right]

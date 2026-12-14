import re
import time
from math import ceil
from random import SystemRandom
from uuid import uuid4

from . import rules
from .economy import Economy, UserError
from .marriages import Marriages
from .panel_settings import economy_config
from .storage import Session, Storage

NAV = frozenset({"hub", "balance", "daily", "top", "profile", "casino", "marriage"})
LIVE = frozenset({"active", "spinning"})
CELL_ACTION = re.compile(r"cell(?:[0-9]|1[0-5])")
SPIN_UPLOAD_GRACE = 25


class Service:
    def __init__(self, config, *, clock=time.time, rng=None):
        self.config = config
        self.storage = Storage(config.db)
        self.economy = Economy(config, self.storage)
        self.marriages = Marriages()
        self.clock = clock
        self.rng = rng if rng is not None else SystemRandom()

    def guild_config(self, guild):
        with self.storage.connect() as db:
            return economy_config(db, guild, self.config)

    def now(self):
        return int(self.clock())

    def open(self, kind, guild, user, channel, message, operation, *, other=None, is_bot=False):
        with self.storage.transaction() as db:
            now = self.now()
            if kind == "casino":
                active = self._find_game(db, guild, user, live=True)
                if active:
                    return self._recover(db, active, channel, message, now)
            screen = Session(uuid4().hex, guild, user, kind, None, "screen", 0, {}, None,
                             now + economy_config(db, guild, self.config).screen_timeout, channel, message, now)
            self._populate(db, screen, kind, operation, now, other)
            if kind == "proposal":
                self._prepare_proposal(db, screen, other, now)
            if kind == "divorce":
                self._prepare_divorce(db, screen, now)
            self.storage.insert(db, screen)
            if kind == "proposal":
                self.marriages.propose(db, screen, other, is_bot)
            return screen

    def _populate(self, db, session, kind, operation, now, other=None):
        session.kind = kind
        session.state = {}
        if kind == "profile":
            session.state["subject"] = other if other is not None else session.owner_id
            self.economy.wallet(db, session.guild_id, session.state["subject"], now)
        if kind == "daily":
            session.state = self.economy.daily(db, session.guild_id, session.owner_id, operation, now)
        if kind == "casino":
            session.state["has_last"] = bool(self._find_game(db, session.guild_id, session.owner_id, live=False))
        self.economy.wallet(db, session.guild_id, session.owner_id, now)

    def _prepare_proposal(self, db, session, recipient, now):
        if recipient is None:
            raise UserError("Выберите участника сервера.")
        session.kind = "proposal"
        session.expires_at = now + economy_config(db, session.guild_id, self.config).proposal_timeout
        session.state = {"other": recipient}

    def _prepare_divorce(self, db, session, now):
        session.kind = "divorce"
        spouse = self.marriages.spouse(db, session.guild_id, session.owner_id)
        if not spouse:
            session.status = "finished"
            session.result = {"code": "single", "at": now}
        else:
            session.state = {"other": spouse["user_id"], "marriage": spouse["id"]}

    @staticmethod
    def _find_game(db, guild, user, *, live):
        if live:
            row = db.execute(
                "SELECT * FROM sessions WHERE guild_id=? AND owner_id=? AND status IN ('active', 'spinning')",
                (guild, user),
            ).fetchone()
            return Session.from_row(row)
        return Session.from_row(db.execute(
            """SELECT s.* FROM sessions AS s JOIN ledger AS l
               ON l.guild_id=s.guild_id AND l.user_id=s.owner_id AND l.operation='finish:' || s.id
               WHERE s.guild_id=? AND s.owner_id=? AND s.status='finished'
               ORDER BY l.rowid DESC LIMIT 1""", (guild, user),
        ).fetchone())

    def _recover(self, db, game, channel, message, now):
        if game.status in LIVE:
            self._resolve_due(db, game, now, allow_unexpired=True)
        if game.status == "spinning" and economy_config(db, game.guild_id, self.config).spin_seconds:
            game.expires_at = max(game.expires_at, now + SPIN_UPLOAD_GRACE)
        game.channel_id, game.message_id = channel, message
        return self.storage.save(db, game, now)

    def get(self, session_id):
        with self.storage.connect() as db:
            return self.storage.get(db, session_id)

    def account(self, guild, user):
        with self.storage.connect() as db, db:
            db.execute("BEGIN")
            row = db.execute("SELECT balance FROM wallets WHERE guild_id=? AND user_id=?",
                             (guild, user)).fetchone()
            stats = db.execute("SELECT game, played, won FROM game_stats WHERE guild_id=? AND user_id=?",
                               (guild, user)).fetchall()
            return {"balance": row["balance"] if row else economy_config(db, guild, self.config).start_balance,
                    "stats": {item["game"]: dict(item) for item in stats},
                    "style": self.economy.style(db, guild, user),
                    "spouse": self.marriages.spouse(db, guild, user)}

    def allowed(self, session, move):
        if session.kind == "proposal":
            return session.status == "screen" and move in {"accept", "decline"}
        if session.kind == "divorce":
            return session.status == "screen" and move in {"divorce_yes", "divorce_no"}
        if session.status == "screen":
            if session.kind == "hub":
                return move.startswith("nav_") and move[4:] in NAV - {"hub"}
            if session.kind == "casino":
                return (move == "nav_hub" or move == "last" and session.state.get("has_last")
                        or move.startswith("game_") and move[5:] in rules.GAMES)
            if session.kind == "settings":
                return move in {"frame", "background", "back"}
            if session.kind == "marriage":
                return move in {"nav_hub", "propose", "divorce"}
            return move == "nav_hub" or (session.kind == "profile" and move == "settings"
                                        and session.state["subject"] == session.owner_id)
        if session.status == "draft":
            return (move in {"stake", "nav_casino"} or move == "choose" and session.kind in {"coin", "roulette"}
                    or move == "confirm" and self.draft_ready(session))
        if session.status == "active":
            match session.kind:
                case "mines":
                    return move == "cash" or CELL_ACTION.fullmatch(move) is not None
                case "blackjack":
                    return move in {"hit", "stand"}
                case "coin":
                    return move == "flip"
        return False

    def _checked(self, db, session_id, version, move, guild, user, channel, message, now):
        session = self.storage.get(db, session_id)
        if not session or (session.guild_id, session.channel_id, session.message_id) != (guild, channel, message):
            raise UserError("Этот экран недоступен. Откройте его заново.")
        participant = session.state["other"] if session.kind == "proposal" else session.owner_id
        if participant != user:
            raise UserError("Эта кнопка предназначена для другого участника.")
        if session.version != version or session.expires_at <= now or session.status == "finished":
            raise UserError("Кнопка устарела. Игру или её результат можно открыть через /казино.")
        if not self.allowed(session, move):
            raise UserError("Действие недоступно на этом экране.")
        return session

    def check(self, session_id, version, move, guild, user, channel, message):
        with self.storage.connect() as db:
            return self._checked(db, session_id, version, move, guild, user, channel, message, self.now())

    def apply(self, session_id, version, move, guild, user, channel, message, operation, values=()):
        with self.storage.transaction() as db:
            now = self.now()
            session = self._checked(db, session_id, version, move, guild, user, channel, message, now)
            if session.kind == "proposal":
                self.marriages.resolve(db, session, move, now)
            elif session.kind == "divorce":
                self.marriages.divorce(db, session, move, now)
            elif move.startswith("nav_") or move == "last":
                target = move[4:] if move.startswith("nav_") else "casino"
                game = None
                if target == "casino":
                    game = self._find_game(db, guild, user, live=True)
                    if move == "last" and game is None:
                        game = self._find_game(db, guild, user, live=False)
                if game:
                    session.expires_at = now
                    self.storage.save(db, session, now)
                    return self._recover(db, game, channel, message, now)
                session.status, session.stake = "screen", None
                self._populate(db, session, target, operation, now)
            elif move.startswith("game_"):
                session.kind, session.status = move[5:], "draft"
                session.state = {}
            elif move in {"settings", "back"}:
                self._populate(db, session, "settings" if move == "settings" else "profile", operation, now)
            elif move in {"frame", "background"}:
                self.economy.set_style(db, guild, user, move, self._one(values))
            elif move == "propose":
                if len(values) != 2 or type(values[0]) is not int or type(values[1]) is not bool:
                    raise UserError("Выберите участника сервера.")
                recipient, is_bot = values
                self._prepare_proposal(db, session, recipient, now)
                self.marriages.propose(db, session, recipient, is_bot)
            elif move == "divorce":
                self._prepare_divorce(db, session, now)
            elif session.status == "draft":
                self._draft(db, session, move, values, now)
            else:
                self._play(db, session, move, now)
            if session.status in {"screen", "draft"} and session.kind != "proposal":
                session.expires_at = now + economy_config(db, guild, self.config).screen_timeout
            return self.storage.save(db, session, now)

    @staticmethod
    def _one(values):
        if len(values) != 1:
            raise UserError("Выберите один вариант.")
        return values[0]

    @staticmethod
    def draft_ready(session):
        choice = session.state.get("choice")
        if session.kind == "coin" and choice not in rules.SIDES:
            return False
        if session.kind == "roulette":
            if choice not in rules.ROULETTE_BETS or (choice == "number" and "number" not in session.state):
                return False
        return session.stake is not None

    def _draft(self, db, session, move, values, now):
        if move == "choose":
            choice = self._one(values)
            options = rules.SIDES if session.kind == "coin" else rules.ROULETTE_BETS
            if choice not in options:
                raise UserError("Выберите ставку из списка.")
            session.state["choice"] = choice
        elif move == "stake":
            self._store_bet(db, session, values)
        elif move == "confirm":
            guild, user = session.guild_id, session.owner_id
            if self._find_game(db, guild, user, live=True):
                raise UserError("У вас уже есть партия. Откройте /казино.")
            config = economy_config(db, guild, self.config)
            self.economy.apply(db, guild, user, f"bet:{session.id}", "bet", -session.stake, now)
            session.state, outcome = rules.start(session.kind, session.stake, session.state,
                                                 config.mines, self.rng)
            session.status = "spinning" if session.kind == "roulette" else "active"
            if session.status == "spinning":
                session.state["animation_seconds"] = config.spin_seconds
            duration = config.game_timeout
            if session.status == "spinning":
                duration = SPIN_UPLOAD_GRACE if config.spin_seconds else 0
            session.expires_at = now + duration
            if outcome:
                self._finish(db, session, outcome, now)

    def _store_bet(self, db, session, values):
        exact = session.kind == "roulette" and session.state.get("choice") == "number"
        if len(values) != (2 if exact else 1):
            raise UserError("Проверьте поля ставки.")
        if not re.fullmatch(r"[0-9]{1,13}", values[0].strip()):
            raise UserError("Ставка должна быть целым числом.")
        stake = int(values[0].strip())
        config = economy_config(db, session.guild_id, self.config)
        if not config.min_bet <= stake <= config.max_bet:
            raise UserError(f"Ставка от {config.min_bet} до {config.max_bet} очков.")
        if exact:
            number = values[1].strip()
            if not re.fullmatch(r"[0-9]{1,2}", number) or int(number) not in rules.WHEEL:
                raise UserError("Введите номер от 0 до 36.")
            session.state["number"] = int(number)
        session.stake = stake

    def _play(self, db, session, move, now):
        try:
            rules.validate_active(session.kind, session.state)
        except rules.CorruptState:
            self._refund(db, session, now)
            return
        try:
            outcome = rules.action(session.kind, session.stake, session.state, move)
        except rules.RuleError as error:
            raise UserError(str(error)) from error
        if outcome:
            self._finish(db, session, outcome, now)
        else:
            session.expires_at = now + economy_config(db, session.guild_id, self.config).game_timeout

    def _finish(self, db, session, outcome, now, *, timed_out=False):
        guild, user = session.guild_id, session.owner_id
        refunded = outcome.code in {"refund", "timeout_refund"}
        reason = "refund" if refunded else "settlement"
        balance = self.economy.apply(db, guild, user, f"finish:{session.id}", reason, outcome.payout, now)
        if not refunded:
            won = outcome.code in {"win", "cash", "cleared", "natural"}
            self.economy.stats(db, guild, user, session.kind, won)
        session.status = "finished"
        session.result = {"code": outcome.code, "payout": outcome.payout, "net": outcome.payout - session.stake,
                          "balance": balance, "timed_out": timed_out}

    def _refund(self, db, session, now):
        session.state = {}
        self._finish(db, session, rules.Outcome("refund", session.stake), now)

    def _resolve_due(self, db, session, now, *, allow_unexpired=False):
        try:
            rules.validate_active(session.kind, session.state)
        except rules.CorruptState:
            self._refund(db, session, now)
            return True
        if allow_unexpired and session.expires_at > now:
            return False
        outcome = rules.timeout(session.kind, session.stake, session.state)
        self._finish(db, session, outcome, now, timed_out=session.status != "spinning")
        return True

    def spin_displayed(self, session, duration=None):
        if duration is None:
            duration = self.guild_config(session.guild_id).spin_seconds
        if not duration:
            return session
        with self.storage.transaction() as db:
            current = self.storage.get(db, session.id)
            if (not current or current.status != "spinning" or current.version != session.version
                    or current.message_id != session.message_id):
                return None
            started_at = self.clock()
            current.expires_at = ceil(started_at + duration)
            return self.storage.save(db, current, int(started_at))

    def settle_spin(self, session_id):
        with self.storage.transaction() as db:
            now = self.now()
            session = self.storage.get(db, session_id)
            if session is None or session.status != "spinning" or session.expires_at > now:
                return session
            self._resolve_due(db, session, now)
            return self.storage.save(db, session, now)

    def expire(self):
        updated = []
        with self.storage.transaction() as db:
            now = self.now()
            rows = db.execute(
                """SELECT * FROM sessions WHERE expires_at<=? AND
                   (status IN ('active', 'spinning') OR (kind='proposal' AND status='screen'))""",
                (now,),
            ).fetchall()
            for row in rows:
                session = Session.from_row(row)
                if session.kind == "proposal":
                    self.marriages.resolve(db, session, "expire", now)
                else:
                    self._resolve_due(db, session, now)
                updated.append(self.storage.save(db, session, now))
        return updated

"""Giveaways use the original Discord message ID and never touch player balances."""
import json
import re
from dataclasses import dataclass
from random import SystemRandom

from .config import Config
from .economy import UserError
from .panel_settings import economy_config

DURATION = re.compile(r"(?:([0-9]+)д)?(?:([0-9]+)ч)?(?:([0-9]+)м)?")
RETRY_INTERVAL = 10


def parse_fields(prize, duration, slots):
    prize = " ".join(prize.split())
    if not 1 <= len(prize) <= 80:
        raise UserError("Укажите приз длиной до 80 символов.")
    match = DURATION.fullmatch(duration.strip().lower().replace(" ", "")) if len(duration) <= 32 else None
    if not match:
        raise UserError("Укажите срок по образцу 1д, 1ч, 1м или 1д2ч30м.")
    days, hours, minutes = map(int, match.groups("0"))
    seconds = (days * 24 + hours) * 3600 + minutes * 60
    if not 60 <= seconds <= 9999 * 86400:
        raise UserError("Длительность должна быть от 1 минуты до 9999 дней.")
    if not re.fullmatch(r"[0-9]{1,2}", slots.strip()) or not 1 <= int(slots) <= 75:
        raise UserError("Количество победителей должно быть от 1 до 75.")
    return prize, seconds, int(slots)


@dataclass(frozen=True)
class Giveaway:
    message_id: int
    guild_id: int
    channel_id: int
    host_id: int
    prize: str
    slots: int
    started: int
    ends: int
    round_no: int
    next_update: int | None
    deleted: int
    entries: int
    winners: tuple[int, ...]


class Giveaways:
    def __init__(self, storage, now, config=None):
        self.storage = storage
        self.now = now
        self.random = SystemRandom()
        self.config = config or Config()

    @staticmethod
    def _read(db, message):
        row = db.execute("""
            SELECT g.*, (SELECT count(*) FROM giveaway_entries e WHERE e.message_id=g.message_id) AS entries,
                   coalesce(r.winners, '[]') AS winners
            FROM giveaways g LEFT JOIN giveaway_rounds r USING(message_id, round_no)
            WHERE g.message_id=?""", (message,)).fetchone()
        if row is None:
            raise UserError("Розыгрыш не найден на этом сервере.")
        return Giveaway(**(dict(row) | {"winners": tuple(json.loads(row["winners"]))}))

    def create(self, message, guild, channel, host, prize, seconds, slots):
        with self.storage.transaction() as db:
            now = self.now()
            db.execute("""INSERT INTO giveaways
                       (message_id, guild_id, channel_id, host_id, prize, slots, started, ends, next_update)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (message, guild, channel, host, prize, slots, now, now+seconds, now))
            return self._read(db, message)

    def join(self, message, guild, channel, user, bot):
        if bot:
            raise UserError("Боты не участвуют в розыгрыше.")
        with self.storage.transaction() as db:
            row = db.execute("""SELECT ends, round_no FROM giveaways WHERE message_id=?
                             AND guild_id=? AND channel_id=? AND deleted=0""",
                             (message, guild, channel)).fetchone()
            if row is None:
                raise UserError("Карточка розыгрыша недоступна.")
            if row["round_no"] or row["ends"] <= self.now():
                raise UserError("Приём заявок уже завершён.")
            cursor = db.execute("INSERT OR IGNORE INTO giveaway_entries VALUES (?, ?)", (message, user))
            return bool(cursor.rowcount)

    def due(self):
        with self.storage.connect() as db:
            return [r[0] for r in db.execute(
                "SELECT message_id FROM giveaways WHERE next_update<=? ORDER BY next_update", (self.now(),))]

    def _draw(self, db, item, request=None):
        previous = {uid for row in db.execute("SELECT winners FROM giveaway_rounds WHERE message_id=?",
                                              (item.message_id,)) for uid in json.loads(row[0])}
        pool = [row[0] for row in db.execute("SELECT user_id FROM giveaway_entries WHERE message_id=?",
                                             (item.message_id,)) if row[0] not in previous]
        if request is not None and not pool:
            raise UserError("Новых кандидатов нет. Прошлый результат сохранён.")
        winners = self.random.sample(pool, min(item.slots, len(pool)))
        now = self.now()
        db.execute("INSERT INTO giveaway_rounds VALUES (?, ?, ?, ?, ?)",
                   (item.message_id, item.round_no + 1, now, request, json.dumps(winners)))
        db.execute("UPDATE giveaways SET round_no=round_no+1, next_update=? WHERE message_id=?",
                   (now, item.message_id))
        return self._read(db, item.message_id)

    def refresh(self, message):
        with self.storage.transaction() as db:
            item = self._read(db, message)
            if item.next_update is None or item.next_update > self.now():
                return None
            if not item.round_no and item.ends <= self.now():
                return self._draw(db, item)
            return item

    def reroll(self, guild, message, request):
        with self.storage.transaction() as db:
            item = self._read(db, message)
            if item.guild_id != guild or item.deleted:
                raise UserError("Розыгрыш не найден на этом сервере.")
            if not item.round_no:
                raise UserError("Дождитесь объявления итогов розыгрыша.")
            if db.execute("SELECT 1 FROM giveaway_rounds WHERE request_id=?", (request,)).fetchone():
                raise UserError("Этот запрос уже обработан.")
            if item.next_update is not None:
                raise UserError("Бот ещё публикует итоги. Попробуйте чуть позже.")
            return self._draw(db, item, request)

    def published(self, item, *, rendered_at=None, failed=False, deleted=False):
        now = self.now()
        with self.storage.transaction() as db:
            next_update = None
            if not deleted:
                if failed:
                    next_update = now + RETRY_INTERVAL
                elif not item.round_no:
                    shown = now if rendered_at is None else rendered_at
                    interval = economy_config(db, item.guild_id, self.config).giveaway_refresh
                    next_update = max(now, shown + interval)
                if not item.round_no:
                    next_update = min(next_update, item.ends)
            db.execute("""UPDATE giveaways SET next_update=?, deleted=?
                       WHERE message_id=? AND round_no=?""",
                       (next_update, int(deleted), item.message_id, item.round_no))

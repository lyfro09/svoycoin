import json
import re
from dataclasses import replace
from time import time

class SettingsConflict(ValueError):
    pass


ECONOMY_FIELDS = (
    "start_balance", "daily_reward", "daily_interval", "min_bet", "max_bet",
    "mines", "game_timeout", "screen_timeout", "proposal_timeout", "spin_seconds", "giveaway_refresh",
)
APPLICATION_FIELDS = {
    "approve": bool, "interval": int, "join_role": str, "tag_role": str,
    "voice_lobby": str, "voice_banner": bool, "publish_logs": bool,
}
SNOWFLAKE = re.compile(r"[1-9][0-9]{0,19}")

def economy_config(db, guild, base):
    row = db.execute("SELECT overrides FROM panel_settings WHERE guild_id=? AND bot='economy'",
                     (str(guild),)).fetchone()
    return replace(base, **json.loads(row[0])) if row else base


class PanelSettings:
    def __init__(self, storage, defaults):
        self.storage = storage
        self.defaults = defaults

    @staticmethod
    def read(db, guild, bot):
        row = db.execute("SELECT revision, overrides FROM panel_settings WHERE guild_id=? AND bot=?",
                         (guild, bot)).fetchone()
        return (row["revision"], json.loads(row["overrides"])) if row else (0, {})

    def get(self, guild, bot, defaults):
        with self.storage.connect() as db:
            revision, overrides = self.read(db, guild, bot)
            history = db.execute("""SELECT revision, created, archived FROM panel_changes
                                  WHERE guild_id=? AND bot=? ORDER BY id DESC LIMIT 10""",
                                 (guild, bot)).fetchall()
        return {"revision": revision, "values": defaults | overrides, "defaults": defaults,
                "history": [dict(row) for row in history]}

    def save(self, guild, bot, revision, patch, actor, inventory):
        if type(revision) is not int or type(patch) is not dict:
            raise ValueError("Проверьте значения полей.")
        with self.storage.transaction() as db:
            current, overrides = self.read(db, guild, bot)
            if revision != current:
                raise SettingsConflict("Настройки уже изменились. Откройте свежую версию.")
            new = dict(overrides)
            for key, value in patch.items():
                self.validate(bot, key, value, inventory)
                if value is None:
                    new.pop(key, None)
                else:
                    new[key] = value
            if bot == "economy":
                replace(self.defaults, **new)
            if new == overrides:
                return current
            updated = current + 1
            payload = json.dumps(new, ensure_ascii=False, sort_keys=True)
            db.execute("""INSERT INTO panel_settings VALUES (?, ?, ?, ?)
                         ON CONFLICT(guild_id, bot) DO UPDATE SET
                         revision=excluded.revision, overrides=excluded.overrides""",
                       (guild, bot, updated, payload))
            db.execute("""INSERT INTO panel_changes (guild_id, bot, revision, actor, created, overrides)
                         VALUES (?, ?, ?, ?, ?, ?)""",
                       (guild, bot, updated, actor, int(time()), payload))
            return updated

    @staticmethod
    def validate(bot, key, value, inventory):
        kind = (int if key in ECONOMY_FIELDS else None) if bot == "economy" else APPLICATION_FIELDS.get(key)
        if kind is None or value is not None and type(value) is not kind:
            raise ValueError("Проверьте значения полей.")
        if value is None:
            return
        if key == "interval" and not 1000 <= value <= 60_000:
            raise ValueError("Интервал заявок должен быть от 1 до 60 секунд.")
        if kind is int and not 0 <= value <= 10**12:
            raise ValueError("Число выходит за допустимые пределы.")
        if kind is str:
            available = inventory["channels" if key == "voice_lobby" else "roles"]
            if value and not any(option["id"] == value for option in available):
                raise ValueError("Выберите доступную роль или канал этого сервера.")

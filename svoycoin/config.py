from dataclasses import dataclass
from os import environ
from pathlib import Path


@dataclass(frozen=True)
class Config:
    db: Path = Path("data/svoycoin.sqlite3")
    start_balance: int = 1000
    daily_reward: int = 250
    daily_interval: int = 86400
    min_bet: int = 10
    max_bet: int = 10000
    game_timeout: int = 300
    screen_timeout: int = 900
    proposal_timeout: int = 600
    mines: int = 3
    sweep_interval: int = 15
    spin_seconds: int = 3
    giveaway_refresh: int = 5
    token: str = ""
    guild_id: int | None = None

    def __post_init__(self):
        if not 0 <= self.start_balance <= 10**12 or not 1 <= self.daily_reward <= 10**12:
            raise ValueError("Стартовый баланс и ежедневка выходят за допустимые пределы.")
        if not 1 <= self.min_bet <= self.max_bet <= 10**12:
            raise ValueError("Лимиты ставки должны удовлетворять 1 ≤ MIN_BET ≤ MAX_BET ≤ 10¹².")
        if not 1 <= self.mines < 16:
            raise ValueError("Число мин должно быть от 1 до 15.")
        if min(self.daily_interval, self.game_timeout, self.screen_timeout,
               self.proposal_timeout, self.sweep_interval) < 1:
            raise ValueError("Интервалы и тайм-ауты должны быть положительными.")
        if not 1 <= self.giveaway_refresh <= 60:
            raise ValueError("Карточка розыгрыша обновляется с интервалом от 1 до 60 секунд.")
        if not 0 <= self.spin_seconds <= 10:
            raise ValueError("Длительность розыгрыша должна быть от 0 до 10 секунд.")

    @classmethod
    def from_env(cls):
        defaults = cls()
        numbers = {key: int(environ.get(f"SVOYCOIN_{key.upper()}", getattr(defaults, key)))
                   for key in ("start_balance", "daily_reward", "daily_interval", "min_bet",
                               "max_bet", "game_timeout", "screen_timeout", "proposal_timeout",
                               "mines", "sweep_interval", "spin_seconds", "giveaway_refresh")}
        guild = environ.get("DISCORD_GUILD_ID", "").strip()
        data_dir = Path(environ.get("DATA_DIR", "").strip() or defaults.db.parent)
        db = environ.get("SVOYCOIN_DB", "").strip() or data_dir / defaults.db.name
        token = environ.get("DISCORD_TOKEN", "").strip() or environ.get("DISCORD_BOT_TOKEN", "").strip()
        return cls(db=Path(db).expanduser(), token=token,
                   guild_id=int(guild) if guild else None, **numbers)

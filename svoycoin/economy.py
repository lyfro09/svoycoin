class UserError(ValueError):
    pass


FRAMES = {"acid": "Контрастная", "chalk": "Серебро", "copper": "Дым"}
BACKGROUNDS = {"graphite": "Графит", "paper": "Бумага", "olive": "Сланец"}


class Economy:
    def __init__(self, config, storage):
        self.config = config
        self.storage = storage

    def wallet(self, db, guild, user, now):
        created = db.execute(
            "INSERT INTO wallets (guild_id, user_id, balance) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
            (guild, user, self.config.start_balance),
        )
        if created.rowcount:
            self._ledger(db, guild, user, f"start:{user}", "start",
                         self.config.start_balance, self.config.start_balance, now)
        return db.execute("SELECT balance, daily_at FROM wallets WHERE guild_id=? AND user_id=?",
                          (guild, user)).fetchone()

    @staticmethod
    def _ledger(db, guild, user, key, reason, delta, balance, now):
        db.execute("INSERT INTO ledger VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (key, guild, user, reason, delta, balance, now))

    def apply(self, db, guild, user, key, reason, delta, now):
        self.wallet(db, guild, user, now)
        balance = db.execute(
            """UPDATE wallets SET balance=balance+? WHERE guild_id=? AND user_id=?
               AND balance+? >= 0 RETURNING balance""", (delta, guild, user, delta),
        ).fetchone()
        if balance is None:
            raise UserError("На балансе недостаточно СВОЙcoin.")
        self._ledger(db, guild, user, key, reason, delta, balance["balance"], now)
        return balance["balance"]

    def daily(self, db, guild, user, operation, now):
        wallet = self.wallet(db, guild, user, now)
        due = now if wallet["daily_at"] is None else wallet["daily_at"] + self.config.daily_interval
        key = f"daily:{operation}"
        duplicate = db.execute("SELECT 1 FROM ledger WHERE guild_id=? AND operation=?",
                               (guild, key)).fetchone()
        if now < due or duplicate:
            return {"reward": 0, "due": due, "balance": wallet["balance"]}
        balance = self.apply(db, guild, user, key, "daily", self.config.daily_reward, now)
        db.execute("UPDATE wallets SET daily_at=? WHERE guild_id=? AND user_id=?", (now, guild, user))
        return {"reward": self.config.daily_reward, "due": now + self.config.daily_interval,
                "balance": balance}

    @staticmethod
    def stats(db, guild, user, game, won):
        db.execute(
            """INSERT INTO game_stats VALUES (?, ?, ?, 1, ?)
               ON CONFLICT (guild_id, user_id, game) DO UPDATE SET played=played+1, won=won+excluded.won""",
            (guild, user, game, int(won)),
        )

    @staticmethod
    def style(db, guild, user):
        row = db.execute("SELECT frame, background FROM profiles WHERE guild_id=? AND user_id=?",
                         (guild, user)).fetchone()
        return dict(row) if row else {"frame": "acid", "background": "graphite"}

    def set_style(self, db, guild, user, key, value):
        choices = {"frame": FRAMES, "background": BACKGROUNDS}
        if key not in choices or value not in choices[key]:
            raise UserError("Такое оформление недоступно.")
        style = self.style(db, guild, user)
        style[key] = value
        db.execute(
            """INSERT INTO profiles VALUES (?, ?, ?, ?)
               ON CONFLICT (guild_id, user_id) DO UPDATE
               SET frame=excluded.frame, background=excluded.background""",
            (guild, user, style["frame"], style["background"]),
        )

    def leaderboard(self, guild):
        with self.storage.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT user_id, balance FROM wallets WHERE guild_id=? ORDER BY balance DESC, user_id LIMIT 8",
                (guild,),
            )]

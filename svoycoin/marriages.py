from uuid import uuid4

from .economy import UserError


class Marriages:
    @staticmethod
    def spouse(db, guild, user):
        row = db.execute(
            """SELECT other.user_id, couple.id, couple.married_at
               FROM spouses AS mine
               JOIN spouses AS other ON other.guild_id=mine.guild_id AND other.marriage_id=mine.marriage_id
               JOIN marriages AS couple ON couple.guild_id=mine.guild_id AND couple.id=mine.marriage_id
               WHERE mine.guild_id=? AND mine.user_id=? AND other.user_id<>mine.user_id""", (guild, user),
        ).fetchone()
        return dict(row) if row else None

    def propose(self, db, session, recipient, is_bot):
        if recipient == session.owner_id or is_bot:
            raise UserError("Выберите другого участника сервера. Боты не могут вступать в брак.")
        if self.spouse(db, session.guild_id, session.owner_id) or self.spouse(db, session.guild_id, recipient):
            raise UserError("Один из участников уже состоит в браке.")
        db.execute("INSERT INTO proposals VALUES (?, ?, ?, ?, 'pending', ?, NULL)",
                   (session.id, session.guild_id, session.owner_id, recipient, session.expires_at))

    def resolve(self, db, session, move, now):
        recipient = session.state["other"]
        status = {"accept": "accepted", "decline": "declined", "expire": "expired"}[move]
        if status == "accepted":
            if self.spouse(db, session.guild_id, session.owner_id) or self.spouse(db, session.guild_id, recipient):
                status = "unavailable"
            else:
                marriage_id = uuid4().hex
                db.execute("INSERT INTO marriages VALUES (?, ?, ?)", (session.guild_id, marriage_id, now))
                db.executemany("INSERT INTO spouses VALUES (?, ?, ?)",
                               [(session.guild_id, user, marriage_id) for user in (session.owner_id, recipient)])
        resolved = db.execute(
            "UPDATE proposals SET status=?, resolved_at=? WHERE session_id=? AND status='pending'",
            (status, now, session.id),
        )
        if resolved.rowcount != 1:
            raise UserError("Решение по предложению уже принято.")
        session.status = "finished"
        session.result = {"code": status, "at": now}

    def divorce(self, db, session, move, now):
        spouse = self.spouse(db, session.guild_id, session.owner_id)
        if move == "divorce_yes" and (not spouse or spouse["id"] != session.state["marriage"]):
            raise UserError("Этот брак уже расторгнут.")
        if move == "divorce_yes":
            db.execute("DELETE FROM marriages WHERE guild_id=? AND id=?", (session.guild_id, spouse["id"]))
        session.status = "finished"
        session.result = {"code": "divorced" if move == "divorce_yes" else "cancelled", "at": now}

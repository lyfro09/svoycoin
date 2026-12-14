"""Render real application screens using deterministic, local demo sessions."""
import argparse
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from .config import Config
from .giveaways import Giveaway
from .render import Person, RenderData, giveaway_card, render, roulette_gif
from .service import Service


class DemoRandom:
    def choice(self, values):
        return "tails"

    def randrange(self, stop):
        return 17

    def sample(self, population, size):
        return [2, 7, 12]

    def shuffle(self, deck):
        dealt = ["7H", "QS", "5D", "6C", "8S"]
        for card in dealt:
            deck.remove(card)
        deck.extend(reversed(dealt))


def demo_person(name, base, ink, pattern):
    avatar = Image.new("RGB", (192, 192), base)
    draw = ImageDraw.Draw(avatar)
    if pattern == "moon":
        draw.ellipse((21, 21, 171, 171), fill=ink)
        draw.ellipse((63, 1, 187, 129), fill=base)
        for x, y in ((51, 122), (132, 115), (126, 57), (149, 80)):
            draw.line((x - 6, y, x + 6, y), fill=ink, width=2)
            draw.line((x, y - 6, x, y + 6), fill=ink, width=2)
    else:
        for i in range(-90, 193, 21):
            draw.line((0, i, 192, i + 92), fill=ink, width=6)
        draw.polygon(((96, 29), (159, 96), (96, 163), (33, 96)), fill=base, outline=ink, width=5)
        draw.ellipse((75, 75, 117, 117), fill=ink)
    data = BytesIO()
    avatar.save(data, format="PNG")
    return Person(name, data.getvalue())


def generate(output: Path, *, extras=False):
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp:
        config = replace(Config(), db=Path(temp) / "demo.sqlite3", spin_seconds=0)
        service = Service(config, clock=lambda: 1_798_900_000, rng=DemoRandom())
        service.storage.migrate()
        owner = demo_person("Север", "#353535", "#f2f2f2", "moon")
        other = demo_person("Лиса на крыше", "#515151", "#f4f4f4", "signal")
        written = []

        def data_for(session):
            account = service.account(1, 67)
            subject = service.account(1, session.state.get("subject", 67))
            pair = other if session.state.get("other") or subject["spouse"] else None
            ranking = [(owner if row["user_id"] == 67 else other, row["balance"])
                       for row in service.economy.leaderboard(1)]
            return RenderData(session, owner, account["balance"], config, service.now(), owner, pair, subject, ranking)

        def write(filename, session):
            path = output / f"{filename}.png"
            path.write_bytes(render(data_for(session)))
            written.append(path)

        def open_screen(kind, message, **kwargs):
            return service.open(kind, 1, 67, 1, message, f"slash-{message}", **kwargs)

        def act(s, move, *values, user=67):
            return service.apply(s.id, s.version, move, s.guild_id, user, s.channel_id,
                                 s.message_id, f"{s.id}-{s.version}", values)

        def game(kind, message, stake, choice=None):
            s = act(open_screen("casino", message), f"game_{kind}")
            if choice:
                s = act(s, "choose", choice)
            s = act(s, "stake", *stake)
            if extras:
                write(f"подготовка-{kind}", s)
            return act(s, "confirm")

        write("01-хаб", open_screen("hub", 101))
        s = open_screen("proposal", 103, other=68)
        if extras:
            write("предложение", s)
        write("03-свадьба", act(s, "accept", user=68))
        s = game("coin", 104, ("100",), "tails")
        if extras:
            write("бросок", s)
        write("04-монетка-результат", act(s, "flip"))
        s = game("mines", 105, ("200",))
        write("05-бомбочки-до-хода", s)
        s = act(s, "cell5")
        write("06-бомбочки-после-хода", s)
        s = act(s, "cash")
        if extras:
            write("бомбочки-итог", s)
        s = game("roulette", 106, ("25", "17"), "number")
        animation = output / "10-рулетка-анимация.gif"
        animation.write_bytes(roulette_gif(data_for(s), Config().spin_seconds))
        written.append(animation)
        if extras:
            write("розыгрыш", s)
        write("07-рулетка-результат", service.settle_spin(s.id))
        s = game("blackjack", 107, ("150",))
        write("08-блэкджек-до-хода", s)
        s = act(s, "hit")
        write("09-блэкджек-после-хода", s)
        s = act(s, "stand")
        if extras:
            write("блэкджек-итог", s)
        s = open_screen("profile", 102)
        write("02-профиль", s)
        if extras:
            giveaway = Giveaway(1456738240192804363, 1, 2, 3, "Discord Nitro на месяц", 3,
                                0, 100000, 0, 0, 0, 147, ())
            for label, item in (("розыгрыш", giveaway),
                                ("итоги", replace(giveaway, round_no=1, winners=(1, 3, 7)))):
                path = output / f"{label}.jpg"
                names = [owner, other, Person("Ветер")] if item.round_no else []
                path.write_bytes(giveaway_card(item, 6318 if not item.round_no else item.ends, names))
                written.append(path)
            s = act(act(s, "settings"), "background", "paper")
            write("настройки", s)
            for i, kind in enumerate(("balance", "daily", "daily", "top", "casino", "divorce", "marriage"), 108):
                write(f"{i}-{kind}", open_screen(kind, i))
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("previews"))
    parser.add_argument("--extras", action="store_true", help="Отрисовать дополнительные состояния для проверки")
    args = parser.parse_args()
    for path in generate(args.out, extras=args.extras):
        print(path)


if __name__ == "__main__":
    main()

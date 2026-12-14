from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
from math import cos, radians, sin
from pathlib import Path
from threading import get_ident

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

from . import rules
from .economy import BACKGROUNDS, FRAMES

W, H = 1280, 720
INK = "#091410"
PANEL = "#17221f"
LIGHT = "#f6fbf7"
ACCENT = "#67f6ae"
MUTED = "#bfd0c9"
LINE = "#395249"
ASSETS = Path(__file__).with_name("assets")
PROFILE_BG = {"graphite": "koi", "paper": "rooftop", "olive": "shrine"}
PROFILE_FRAME = {"acid": ACCENT, "chalk": "#ecf6ff", "copper": "#b2ed59"}
SCENES = {"balance": "shrine", "daily": "shrine", "top": "koi", "marriage": "bridge",
          "proposal": "bridge", "divorce": "bridge", "casino": "hall", "roulette": "hall",
          "blackjack": "hall", "mines": "shrine", "coin": "rooftop", "hub": "rooftop"}
CODES = {
    "win": "ПОБЕДА", "loss": "ПРОИГРЫШ", "natural": "БЛЭКДЖЕК", "dealer_natural": "БЛЭКДЖЕК ДИЛЕРА",
    "push": "НИЧЬЯ", "bust": "ПЕРЕБОР", "cash": "ЗАБРАНО", "cleared": "ПОЛЕ ОТКРЫТО",
    "mine": "МИНА", "refund": "СТАВКА ВОЗВРАЩЕНА", "timeout_refund": "СТАВКА ВОЗВРАЩЕНА",
}
GOOD_RESULTS = {"win", "natural", "cash", "cleared"}
BAD_RESULTS = {"loss", "bust", "mine", "dealer_natural"}


@dataclass(frozen=True)
class Person:
    name: str
    avatar: bytes | None = None


@dataclass
class RenderData:
    session: object
    owner: Person
    balance: int
    config: object
    now: int
    subject: Person | None = None
    other: Person | None = None
    account: dict = field(default_factory=dict)
    ranking: list = field(default_factory=list)


def font(size, face):
    return _thread_font(size, face, get_ident())


@lru_cache(maxsize=192)
def _thread_font(size, face, thread_id):
    path = ASSETS / ("Oswald.ttf" if face == "display" else "Manrope.ttf")
    result = ImageFont.truetype(path, size)
    result.set_variation_by_axes([700 if face == "display" else {"bold": 800, "body": 610}.get(face, 480)])
    return result


@lru_cache(maxsize=6)
def backdrop(scene):
    with Image.open(ASSETS / f"{scene}.jpg") as art:
        image = ImageOps.fit(art.convert("RGB"), (W, H), Image.Resampling.LANCZOS)
    # Leave the illustrated side bright and fade the text area into dark jade.
    strength = {"koi": 560, "rooftop": 586, "shrine": 680, "hall": 730, "bridge": 643, "gift": 640}[scene]
    mask = Image.new("L", (W, 1))
    mask.putdata([round(236 * (1 - min(1, max(0, (x - strength + 250) / 500))) ** .8)
                  for x in range(W)])
    return Image.composite(Image.new("RGB", (W, H), "#08120f"), image, mask.resize((W, H)))


def scene_for(data):
    if data.session.kind in ("profile", "settings"):
        return PROFILE_BG[data.account["style"]["background"]]
    return SCENES[data.session.kind]


def money(value):
    return f"{value:,}".replace(",", " ")


def signed(value):
    return ("+" if value > 0 else "−" if value < 0 else "") + money(abs(value))


def remaining(seconds):
    minutes, seconds = divmod(max(0, seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} ч {minutes:02} мин"
    return f"{minutes} мин {seconds:02} сек"


class Canvas:
    def __init__(self, image=None, *, scene="rooftop"):
        self.image = backdrop(scene).copy() if image is None else image
        self.draw = ImageDraw.Draw(self.image)

    def text(self, xy, value, size, color=LIGHT, *, face="body", width=None, anchor="lt", fit=False):
        value = str(value).replace("\n", " ").replace("\r", " ").replace("\t", " ")
        f = font(size, face)
        if fit and width and f.getlength(value) > width:
            f = font(max(9, int(size * width / f.getlength(value))), face)
        if width is not None and f.getlength(value) > width:
            low, high = 0, len(value)
            while low < high:
                middle = (low + high + 1) // 2
                if f.getlength(value[:middle] + "…") <= width:
                    low = middle
                else:
                    high = middle - 1
            value = value[:low].rstrip() + "…"
        self.draw.text(xy, value, font=f, fill=color, anchor=anchor)

    def line(self, coords, color=LINE, width=2):
        self.draw.line(coords, fill=color, width=width)

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.draw.ellipse(box, fill=fill, outline=outline, width=width)

    def title(self, xy, value, size, color=LIGHT, **kwargs):
        self.text(xy, value, size, color, face="bold", **kwargs)

    def panel(self, box, radius=24, *, jade=False, opacity=208):
        x, y, right, bottom = box
        layer = Image.new("RGBA", (right - x + 1, bottom - y + 1))
        fill = (22, 86, 60) if jade else (24, 37, 34)
        border = (99, 245, 169, 165) if jade else (212, 255, 234, 52)
        ImageDraw.Draw(layer).rounded_rectangle((0, 0, right-x, bottom-y), radius,
                                                fill=(*fill, opacity), outline=border, width=2)
        self.image.paste(layer, (x, y), layer)

    def bar(self, x, y, w, fraction, h=9):
        self.draw.rounded_rectangle((x, y, x + w, y + h), h//2, "#395148")
        if fraction:
            self.draw.rounded_rectangle((x, y, x + max(h, round(w*fraction)), y + h), h//2, ACCENT)

    def crest(self, x, y, r, color=ACCENT):
        # Three leaves on a single stem.
        for angle in (-46, 0, 46):
            a = radians(angle)
            def point(u, v):
                return x + (u*cos(a) - v*sin(a))*r, y + (u*sin(a) + v*cos(a))*r
            offset = 0 if angle == 0 else .19
            self.draw.polygon([point(u, v + offset) for u, v in
                               [(0, -1), (.23, -.52), (.18, -.27), (0, .04),
                                (-.18, -.27), (-.23, -.52)]], fill=color)
        self.draw.polygon([(x, y+.28*r), (x+.18*r, y+.55*r), (x, y+.82*r),
                           (x-.18*r, y+.55*r)], fill=color)

    def header(self, section):
        self.crest(84, 66, 29)
        self.title((123, 61), "СВОИ", 32, anchor="lm")
        self.line((242, 48, 242, 78), LINE, 2)
        self.text((270, 63), section, 24, ACCENT, anchor="lm")

    def footer(self, person, balance, right):
        self.line((64, 602, right, 602))
        self.avatar(person, 66, 626, 48, MUTED)
        self.title((135, 648), person.name, 28, width=right-458, anchor="lm")
        amount = f"{money(balance)} оч."
        width = min(260, round(font(29, "bold").getlength(amount)))
        self.panel((right-width-40, 619, right, 682), 20, opacity=233)
        self.title((right-20, 648), amount, 29, ACCENT, width=260, fit=True, anchor="rm")

    def avatar(self, person, x, y, size, ring=ACCENT):
        edge = 3 if size > 65 else 1
        pad = 12
        scale = 3
        diameter = size + 2*pad
        frame = Image.new("RGBA", (diameter*scale, diameter*scale))
        pen = ImageDraw.Draw(frame)
        def bounds(margin):
            a = (pad-margin)*scale
            b = (pad+size+margin)*scale - 1
            return a, a, b, b
        pen.ellipse(bounds(edge), ring)
        if size > 100:
            for a in (12, 192):
                pen.arc(bounds(11), a, a+120, fill=ring, width=scale*2)
        mask = Image.new("L", (size*scale, size*scale))
        ImageDraw.Draw(mask).ellipse((0, 0, size*scale-1, size*scale-1), fill=255)
        try:
            avatar = Image.open(BytesIO(person.avatar or b""))
            with avatar:
                avatar = ImageOps.fit(avatar.convert("RGB"), (size, size), Image.Resampling.LANCZOS)
        except (OSError, ValueError, Image.DecompressionBombError):
            avatar = Image.new("RGB", (size, size), PANEL)
            initial = person.name.strip()[:1].upper() or "?"
            ImageDraw.Draw(avatar).text((size/2, size/2), initial, font=font(int(size*.53), "bold"),
                                        fill=ring, anchor="mm")
        frame = frame.resize((diameter, diameter), Image.Resampling.LANCZOS)
        frame.paste(avatar, (pad, pad), mask.resize((size, size), Image.Resampling.LANCZOS))
        self.image.paste(frame, (x-pad, y-pad), frame)

    def coin(self, x, y, r, label=None):
        for inset, fill in ((0, "#0b3d2c"), (5, "#80f7b4"), (10, "#194f3a"),
                            (22, "#64d99b"), (25, "#0d3025")):
            s = r - inset
            self.ellipse((x-s, y-s, x+s, y+s), fill)
        for degrees in range(0, 360, 6):
            a = radians(degrees)
            self.line((x+cos(a)*(r-12), y+sin(a)*(r-12), x+cos(a)*(r-20), y+sin(a)*(r-20)), ACCENT)
        if label:
            self.title((x, y-5), label, round(r*.84), ACCENT, anchor="mm")
        else:
            self.crest(x, y+6, r*.78)

    def png(self):
        target = BytesIO()
        self.image.save(target, format="PNG", compress_level=4)
        return target.getvalue()


def _hub(c, d):
    c.header("ЭКОНОМИКА")
    c.avatar(d.owner, 68, 139, 86)
    c.title((186, 178), d.owner.name, 50, anchor="lm", width=501)
    c.panel((62, 269, 685, 473), 32, jade=True, opacity=165)
    c.coin(174, 371, 83)
    c.text((292, 311), "Ваш баланс", 29, MUTED)
    c.title((289, 392), money(d.balance), 73, width=369, fit=True, anchor="lm")
    stats = d.account.get("stats", {}).values()
    for i, (label, value) in enumerate((("Ежедневка", signed(d.config.daily_reward)),
                                         ("Партий", sum(row["played"] for row in stats)),
                                         ("Побед", sum(row["won"] for row in stats)))):
        x = 68 + i*222
        c.text((x, 530), label, 28, MUTED)
        c.title((x, 609), value, 44, ACCENT if not i else LIGHT, anchor="lm", width=191, fit=True)


def _balance(c, d):
    c.header("КОШЕЛЁК")
    c.text((64, 169), "Доступно очков", 36, MUTED)
    c.title((58, 312), money(d.balance), 126, width=627, fit=True, anchor="lm")
    c.line((64, 435, 640, 435))
    c.avatar(d.owner, 78, 493, 112)
    c.title((231, 512), d.owner.name, 43, width=456)
    c.text((232, 572), "Личный счёт", 26, MUTED)


def _daily(c, d):
    c.header("ЕЖЕДНЕВКА")
    data = d.session.state
    c.title((61, 156), "Начислено" if data["reward"] else "Уже получено", 52)
    c.title((59, 298), signed(data["reward"]) if data["reward"] else money(d.config.daily_reward),
            106, ACCENT, width=594, fit=True, anchor="lm")
    c.panel((62, 399, 656, 555))
    c.text((92, 427), "Следующая награда через", 28, MUTED)
    c.title((91, 500), remaining(data["due"] - d.now), 43, anchor="lm", width=532, fit=True)


def _leaderboard(c, d):
    c.header("ТОП ПО БАЛАНСУ")
    if not d.ranking:
        c.text((64, 240), "Пока нет участников", 38, MUTED)
    for rank, (person, balance) in enumerate(d.ranking, 1):
        y = 110 + (rank - 1) * 60
        c.panel((61, y, 717, y+54), 16, jade=rank == 1, opacity=225)
        c.title((78, y+25), f"{rank:02}", 25, ACCENT if rank == 1 else MUTED, anchor="lm")
        c.avatar(person, 133, y+8, 39)
        c.title((193, y+25), person.name, 26, width=291, anchor="lm")
        c.title((695, y+25), money(balance), 27, width=199, fit=True, anchor="rm")


def _profile(c, d):
    settings = d.session.kind == "settings"
    style = d.account["style"]
    c.header("ОФОРМЛЕНИЕ" if settings else "ПРОФИЛЬ")
    c.avatar(d.subject or d.owner, 76, 142, 128, PROFILE_FRAME[style["frame"]])
    c.title((245, 151), (d.subject or d.owner).name, 55, width=450)
    if d.other:
        c.avatar(d.other, 247, 228, 35)
        c.text((299, 243), f"В браке  ·  {d.other.name}", 26, MUTED, width=385, anchor="lm")
    else:
        c.text((247, 231), "Вне брака", 28, MUTED)
    stats = d.account["stats"]
    played = sum(row["played"] for row in stats.values())
    won = sum(row["won"] for row in stats.values())
    c.panel((61, 317, 700, 666), 32, opacity=223)
    c.text((96, 352), "Баланс", 27, MUTED)
    c.title((94, 420), money(d.account["balance"]), 50, width=279, fit=True, anchor="lm")
    c.line((395, 354, 395, 444))
    c.text((433, 352), "Доля побед", 27, MUTED)
    c.title((431, 420), f"{won/played:.0%}" if played else "—", 48, ACCENT, anchor="lm")
    ring = (594, 359, 667, 432)
    c.ellipse(ring, outline=LINE, width=8)
    if won and played:
        c.draw.arc(ring, -90, -90 + 360*won/played, fill=ACCENT, width=8)
    c.crest(631, 397, 21)
    c.line((97, 468, 666, 468))
    if settings:
        for i, (name, value) in enumerate((("Рамка", FRAMES[style["frame"]]),
                                           ("Фон", BACKGROUNDS[style["background"]]))):
            c.text((96, 529+i*69), name, 29, MUTED, anchor="lm")
            c.title((665, 529+i*69), value, 30, anchor="rm")
        return
    c.text((96, 491), "Победы / партии", 23, MUTED)
    for index, (key, name) in enumerate(rules.GAMES.items()):
        x = 96 + index*147
        row = stats.get(key, {})
        wins, games = row.get("won", 0), row.get("played", 0)
        c.title((x, 553), f"{wins} / {games}", 30, width=128, fit=True, anchor="lm")
        c.bar(x, 584, 126, wins/games if games else 0)
        c.text((x, 609), name, 23, MUTED, width=129, fit=True)


def _marriage(c, d):
    session = d.session
    code = (session.result or {}).get("code", session.kind)
    values = {
        "proposal": ("ПРЕДЛОЖЕНИЕ", "Предложение ждёт ответа"),
        "accepted": ("В БРАКЕ", "Предложение принято"),
        "declined": ("ОТКЛОНЕНО", "Предложение отклонено"),
        "expired": ("ВРЕМЯ ВЫШЛО", "Срок предложения истёк"),
        "unavailable": ("ПРЕДЛОЖЕНИЕ ЗАКРЫТО", "Один из участников уже в браке"),
        "divorce": ("РАЗВОД", "Подтвердите расторжение брака"),
        "divorced": ("БРАК РАСТОРГНУТ", "Развод подтверждён"),
        "cancelled": ("РАЗВОД ОТМЕНЁН", "Брак сохранён"),
        "single": ("ВНЕ БРАКА", "У вас нет действующего брака"),
        "marriage": ("БРАК", "Выберите участника под карточкой"),
        "married": ("В БРАКЕ", "Текущий брак"),
    }
    if code == "marriage" and d.other:
        code = "married"
    title, sub = values[code]
    c.header("БРАК")
    c.title((60, 135), title.capitalize(), 54, width=655, fit=True)
    c.text((63, 216), sub, 29, MUTED, width=660, fit=True)
    if d.other:
        for x, person in ((195, d.owner), (540, d.other)):
            c.avatar(person, x-79, 316, 158)
            c.title((x, 532), person.name, 32, anchor="mm", width=290)
        for x, color in ((348, LIGHT), (385, ACCENT)):
            c.ellipse((x-32, 362, x+32, 426), outline=color, width=6)
        c.draw.arc((316, 362, 380, 426), 280, 353, fill=LIGHT, width=6)
    else:
        c.avatar(d.owner, 80, 352, 128)
        c.title((250, 412), d.owner.name, 40, width=410, anchor="lm")
    if code == "proposal":
        c.text((63, 567), f"Осталось  {remaining(session.expires_at - d.now)}", 24, ACCENT)


def _casino(c, d):
    c.header("КАЗИНО")
    c.title((60, 133), "Игровой зал", 64)
    labels = {"coin": "Орёл или решка", "mines": "Поле из 16 клеток",
              "roulette": "Европейское колесо", "blackjack": "Против дилера"}
    for index, (key, title) in enumerate(rules.GAMES.items()):
        x, y = 62 + (index % 2)*349, 243 + (index//2)*168
        c.panel((x, y, x+332, y+150), opacity=221)
        c.title((x+22, y+23), title, 34)
        c.text((x+23, y+99), labels[key], 24, MUTED, width=294, fit=True)
        if key == "coin":
            c.ellipse((x+255, y+20, x+301, y+66), outline=ACCENT, width=2)
            c.crest(x+278, y+45, 18)
        elif key == "mines":
            for j in range(4):
                a, b = x+255+j%2*26, y+21+j//2*26
                c.draw.rounded_rectangle((a,b,a+18,b+18), 4, outline=ACCENT, width=2)
        elif key == "roulette":
            for r in (23, 11):
                c.ellipse((x+278-r, y+44-r, x+278+r, y+44+r), outline=ACCENT, width=2)
            c.ellipse((x+288,y+27,x+296,y+35), ACCENT)
        else:
            c.draw.rounded_rectangle((x+252,y+20,x+282,y+58), 5, outline=ACCENT, width=2)
            c.draw.rounded_rectangle((x+266,y+27,x+297,y+65), 5, PANEL, ACCENT, 2)
            c.title((x+282,y+45), "A", 20, ACCENT, anchor="mm")


def _choice(d):
    s = d.session
    choice = s.state.get("choice")
    if s.kind == "coin":
        return rules.SIDES[choice] if choice else "Выберите сторону"
    if s.kind == "roulette":
        if choice == "number":
            return f"Номер {s.state['number']}" if s.state.get("number") is not None else "Введите номер в форме ставки"
        return rules.ROULETTE_BETS[choice] if choice else "Выберите вид ставки"
    return ""


def _bet(c, d):
    s = d.session
    c.header(f"СТАВКА   /   {rules.GAMES[s.kind].upper()}")
    c.title((61, 122), _choice(d) or rules.GAMES[s.kind], 43, width=666, fit=True)
    c.panel((61, 197, 749, 312), jade=True)
    c.text((86, 220), "Ставка", 24, MUTED)
    c.title((85, 270), "—" if s.stake is None else money(s.stake), 38, anchor="lm", width=263, fit=True)
    c.text((404, 220), "Лимиты", 24, MUTED)
    c.title((404, 270), f"{money(d.config.min_bet)} – {money(d.config.max_bet)}",
            32, anchor="lm", width=320, fit=True)
    details = {
        "coin": (("Шансы", "50 / 50"), ("Угадали", "×2"), ("Ошибка", "×0")),
        "mines": (("Мины на поле 4×4", str(d.config.mines)), ("Безопасная клетка", "×1 / P"), ("Попадание на мину", "×0")),
        "roulette": (("Цвет / чётность", "×2"), ("Точное число", "×36"), ("Проигрыш", "×0")),
        "blackjack": (("Победа / натуральный", "×2 / ×2,5"), ("Ничья", "×1"), ("Проигрыш", "×0")),
    }
    notes = {
        "coin": "Выигрыш включает возврат ставки.",
        "mines": "P — шанс выжить. Выплату округляем вниз.",
        "roulette": "Ноль выигрывает только на точном числе 0.",
        "blackjack": "Дилер стоит на 17. Выплату округляем вниз.",
    }
    c.panel((61, 324, 749, 490), opacity=221)
    for i, (label, value) in enumerate(details[s.kind]):
        y = 355 + i*55
        c.text((86, y), label, 28, anchor="lm")
        c.title((723, y), value, 30, ACCENT, anchor="rm")
    c.text((65, 513), notes[s.kind], 24, width=674, fit=True)
    if s.kind != "coin":
        c.text((65, 551), "Выигрыш включает возврат ставки.", 24, MUTED)


def _play_panel(c, s, label, choice=None):
    c.panel((543, 133, 884, 559), 27, opacity=233)
    c.title((568, 175), label, 36, width=292, anchor="lm", fit=True)
    c.line((568, 216, 858, 216))
    if choice:
        c.text((569, 446), "Выбор  ·  " + choice if s.result else choice, 25, MUTED, width=292, fit=True)
    c.line((568, 493, 858, 493))
    c.text((568, 522), "Ставка", 24, MUTED, anchor="lm")
    c.title((858, 522), money(s.stake), 27, width=190, fit=True, anchor="rm")


def _result(c, d):
    s = d.session
    result = s.result
    code = result["code"]
    _play_panel(c, s, CODES[code].capitalize(), _choice(d) if s.state.get("choice") else None)
    color = ACCENT if code in GOOD_RESULTS else "#ffa894" if code in BAD_RESULTS else LIGHT
    c.title((566, 278), signed(result["net"]), 66, color, width=294, fit=True, anchor="lm")
    c.text((569, 339), "Выплата", 25, MUTED)
    c.title((568, 397), money(result["payout"]), 35, anchor="lm", width=287, fit=True)
    if result["timed_out"]:
        c.text((543, 99), "По тайм-ауту", 22, MUTED)


def _coin(c, d):
    s = d.session
    c.header("МОНЕТКА")
    landed = s.state.get("landed") if s.result else None
    c.coin(287, 310, 161, "II" if landed == "tails" else None)
    c.title((287, 526), rules.SIDES[landed] if landed else "Монетка", 46, anchor="mm")
    if s.result:
        _result(c, d)
    else:
        _play_panel(c, s, "Бросок", "Шанс победы   50%")
        c.text((568, 256), "Ваш выбор", 26, MUTED)
        c.title((565, 305), _choice(d), 50, ACCENT)
        c.text((568, 390), "Победа   ×2", 28)


def _mines(c, d):
    s = d.session
    final = s.result is not None
    opened, mines = s.state.get("opened", []), s.state.get("mines", [])
    c.header("БОМБОЧКИ")
    for index in range(16):
        row, col = divmod(index, 4)
        x, y = 63 + col*113, 123 + row*113
        is_mine, is_safe = final and index in mines, index in opened
        fill = "#63342d" if is_mine else "#116140" if is_safe else "#1b2b26"
        edge = "#ff9885" if is_mine else ACCENT if is_safe else "#41594f"
        c.draw.rounded_rectangle((x, y, x+101, y+101), 20, fill, edge, 5 if s.state.get("hit") == index else 2)
        if is_mine or is_safe:
            c.text((x+13, y+11), rules.coordinate(index), 21)
            if is_mine:
                c.line((x+36, y+46, x+66, y+76), LIGHT, 5)
                c.line((x+66, y+46, x+36, y+76), LIGHT, 5)
            else:
                c.draw.polygon(((x+51, y+40), (x+69, y+61), (x+51, y+82), (x+33, y+61)),
                               outline=ACCENT, width=4)
        else:
            c.title((x+51, y+49), rules.coordinate(index), 30, MUTED, anchor="mm")
    if final:
        _result(c, d)
        return
    _play_panel(c, s, f"Мин  {len(mines)}   ·   Ходов  {len(opened)}")
    a, b = rules.mines_ratio(len(mines), len(opened))
    factor = f"{a/b:.3f}".rstrip("0").rstrip(".").replace(".", ",")
    c.title((567, 277), f"×{factor}", 59, ACCENT, width=293, fit=True, anchor="lm")
    if opened:
        c.text((568, 358), "Можно забрать", 27, MUTED)
        c.title((568, 424), money(rules.mines_payout(s.stake, len(mines), len(opened))),
                41, width=291, fit=True, anchor="lm")
    else:
        c.text((568, 352), "Откройте", 31)
        c.text((568, 403), "первую клетку", 31)


WHEEL_CENTER = (303, 351)
WHEEL_RADIUS = 222
POCKET_DEGREES = 360 / len(rules.WHEEL)
POCKET_COLORS = {"black": "#292929", "red": "#9e3936", "green": "#09854b"}
SECTOR_NAMES = {"black": "ЧЁРНОЕ", "red": "КРАСНОЕ", "green": "ЗЕЛЁНОЕ"}


def wheel_stop_angle(number):
    return (-rules.WHEEL.index(number) * POCKET_DEGREES) % 360


@lru_cache(maxsize=1)
def _wheel_plate():
    r = WHEEL_RADIUS
    plate = Image.new("RGBA", (r * 2 + 1, r * 2 + 1))
    draw = ImageDraw.Draw(plate)
    for i, number in enumerate(rules.WHEEL):
        angle = -90 + i * POCKET_DEGREES
        half = POCKET_DEGREES / 2
        draw.pieslice((0, 0, r * 2, r * 2), angle - half, angle + half,
                      fill=POCKET_COLORS[rules.roulette_color(number)], outline="#181818", width=2)
        theta = radians(angle)
        # Tangential labels become upright when their pocket arrives at twelve.
        label = Image.new("RGBA", (40, 40))
        ImageDraw.Draw(label).text((20, 19), str(number), fill=LIGHT, font=font(20, "display"), anchor="mm")
        label = label.rotate(-i * POCKET_DEGREES, resample=Image.Resampling.BICUBIC)
        plate.alpha_composite(label, (round(r+190*cos(theta))-20, round(r+190*sin(theta))-20))
    draw.ellipse((63, 63, r * 2 - 63, r * 2 - 63), fill="#123528", outline="#81eab6", width=2)
    for i in range(24):
        theta = radians(i * 15)
        draw.line((r + 151 * cos(theta), r + 151 * sin(theta),
                   r + 135 * cos(theta), r + 135 * sin(theta)), fill="#3d7558", width=2)
    draw.ellipse((101, 101, r * 2 - 101, r * 2 - 101), fill=INK, outline="#46916b", width=3)
    return plate


def _roul_background(c, d):
    s = d.session
    c.header("ЕВРОПЕЙСКАЯ РУЛЕТКА")
    x, y = WHEEL_CENTER
    r = WHEEL_RADIUS + 14
    c.ellipse((x-r, y-r, x+r, y+r), INK, "#77d9a1", 3)
    if s.result:
        _result(c, d)
    else:
        _play_panel(c, s, "Рулетка", _choice(d))
        c.title((566, 260), "Колесо", 44)
        c.title((566, 332), "вращается", 43, ACCENT, width=286, fit=True)


def _wheel(c, rotation, ball_angle, landed=None):
    x, y = WHEEL_CENTER
    r = WHEEL_RADIUS
    plate = _wheel_plate().rotate(-rotation, resample=Image.Resampling.BICUBIC)
    c.image.paste(plate, (x - r, y - r), plate)
    track = r - 27 if landed is None else r - 52
    bx, by = x + track * cos(radians(ball_angle)), y + track * sin(radians(ball_angle))
    c.ellipse((bx - 7, by - 7, bx + 7, by + 7), ACCENT, INK, 2)
    c.draw.polygon(((x - 15, y - r - 15), (x + 15, y - r - 15), (x, y - r + 17)),
                   fill=ACCENT, outline=INK, width=2)
    if landed is not None:
        half = POCKET_DEGREES / 2
        c.draw.arc((x - r, y - r, x + r, y + r), -90 - half, -90 + half, fill=ACCENT, width=5)
        c.title((x, y - 25), landed, 103, ACCENT, anchor="mm")
        c.text((x, y + 61), SECTOR_NAMES[rules.roulette_color(landed)], 23, MUTED, anchor="mm")
    else:
        c.crest(x, y+5, 85)


def _roulette(c, d):
    _roul_background(c, d)
    landed = d.session.state.get("landed") if d.session.result else None
    rotation = wheel_stop_angle(landed) if landed is not None else 0
    _wheel(c, rotation, -90, landed)


def _gif_palette(frame):
    colors = frame.quantize(colors=224).getpalette()[:224 * 3]
    for kind in ("red", "green"):
        rgb = ImageColor.getrgb(POCKET_COLORS[kind])
        for i in range(16):
            scale = 0.60 + i * 0.05
            colors.extend(round(min(255, channel * scale)) for channel in rgb)
    palette = Image.new("P", (1, 1))
    palette.putpalette(colors)
    return palette


def roulette_gif(data, seconds):
    """Render one complete spin using the outcome that was committed with the bet."""
    number = data.session.state["landed"]
    duration = max(800, seconds * 1000)
    hold = max(320, duration // 6)
    count = min(60, max(10, (duration - hold) // 75))
    frame_ms = max(20, ((duration - hold) // count + 5) // 10 * 10)
    hold = max(100, duration - count * frame_ms)
    distance = 1440 + wheel_stop_angle(number)
    base = Canvas(scene=scene_for(data))
    _roul_background(base, data)
    base.footer(data.owner, data.balance, 884)
    frames = []
    palette = None
    for i in range(count + 1):
        p = i / count
        eased = 1 - (1 - p) ** 2.5
        frame = Canvas(base.image.copy())
        _wheel(frame, distance * eased % 360, -90 - 1080 * (1 - p) ** 2,
               number if i == count else None)
        if i == count:
            frame.draw.rounded_rectangle((559, 231, 870, 415), 16, INK)
            frame.title((714, 282), "Выпало", 34, anchor="mm")
            frame.title((714, 358), number, 70, ACCENT, anchor="mm")
        scaled = frame.image.resize((960, 540), Image.Resampling.LANCZOS)
        if palette is None:
            palette = _gif_palette(scaled)
        frames.append(scaled.quantize(palette=palette, dither=Image.Dither.NONE))
    out = BytesIO()
    frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:],
                   duration=[frame_ms] * count + [hold], optimize=True, disposal=1)
    return out.getvalue()


def _card(c, x, y, card):
    if card is None:
        c.draw.rounded_rectangle((x, y, x+94, y+130), 12, "#103d2a", ACCENT, 2)
        c.draw.rounded_rectangle((x+7, y+7, x+87, y+123), 8, outline="#479876", width=2)
        c.crest(x+47, y+68, 34)
        return
    suit, rank = card[-1], card[:-1]
    color = "#047243" if suit in "HD" else INK
    c.draw.rounded_rectangle((x, y, x+94, y+130), 12, LIGHT, "#9abfac", 2)
    c.title((x + 10, y + 11), rank, 33, color)
    a, b = x + 52, y + 78
    if suit == "D":
        c.draw.polygon(((a, b - 22), (a + 14, b), (a, b + 22), (a - 14, b)), fill=color)
    elif suit in "SH":
        direction = 1 if suit == "H" else -1
        for offset in (-8, 8):
            c.ellipse((a + offset - 10, b - 11, a + offset + 10, b + 9), color)
        c.draw.polygon(((a - 17, b), (a + 17, b), (a, b + direction * 20)), fill=color)
    else:
        for dx, dy in ((-10, 2), (10, 2), (0, -11)):
            c.ellipse((a + dx - 10, b + dy - 10, a + dx + 10, b + dy + 10), color)
    if suit in "SC":
        c.draw.polygon(((a - 7, b + 19), (a + 7, b + 19), (a, b)), fill=color)


def _blackjack(c, d):
    s = d.session
    final = s.result is not None
    player, dealer = s.state.get("player", []), s.state.get("dealer", [])
    c.header("БЛЭКДЖЕК")
    c.panel((61, 110, 512, 579), 30, jade=True, opacity=154)
    for i, (label, hand) in enumerate((("Дилер", dealer), ("Игрок", player))):
        y = 131 + i*230
        hidden = not final and i == 0
        visible = hand[:1] if hidden else hand
        total = rules.hand_total(visible)[0] if visible else "—"
        c.title((86, y+6), label, 28)
        c.title((482, y+6), f"{total} + ?" if hidden else total, 28, ACCENT, anchor="rt")
        cards = [*visible, None] if hidden else visible
        step = min(105, 308 // max(1, len(cards)-1))
        for index, card in enumerate(cards):
            _card(c, 86 + index*step, y+54, card)
        if i == 0:
            c.line((86, 341, 484, 341), "#45805d")
    if final:
        _result(c, d)
    else:
        _play_panel(c, s, "Ваш ход")
        c.title((568, 253), "Взять карту", 37, ACCENT)
        c.text((568, 313), "или остановиться", 28)
        c.text((568, 410), "Дилер стоит на 17", 25, MUTED)


SCREENS = {"hub": _hub, "balance": _balance, "daily": _daily, "top": _leaderboard, "marriage": _marriage,
           "profile": _profile, "settings": _profile, "proposal": _marriage, "divorce": _marriage,
           "casino": _casino, "coin": _coin, "mines": _mines, "roulette": _roulette, "blackjack": _blackjack}


def render(data: RenderData):
    c = Canvas(scene=scene_for(data))
    s = data.session
    draw = _bet if s.status == "draft" else SCREENS[s.kind]
    draw(c, data)
    if s.kind not in {"profile", "settings", "balance", "hub"}:
        balance = data.balance
        if s.kind == "daily":
            balance = s.state["balance"]
        elif s.kind in rules.GAMES and s.result:
            balance = s.result["balance"]
        c.footer(data.owner, balance, 884 if s.kind in rules.GAMES and s.status != "draft" else 717)
    return c.png()


@lru_cache(maxsize=64)
def _prize_lines(prize):
    """Fit up to 80 characters, including unbroken names, in the title area."""
    for size in range(66, 17, -2):
        face = font(size, "bold")
        if face.getlength(prize) <= 602:
            return size, [prize]
        if size > 52:
            continue
        lines = []
        rest = prize
        while rest and len(lines) < 3:
            end = len(rest)
            while end and face.getlength(rest[:end]) > 602:
                end -= 1
            if end < len(rest):
                space = rest.rfind(" ", 0, end+1)
                if space >= end//2:
                    end = space
            lines.append(rest[:end])
            rest = rest[end:].lstrip()
        if not rest and len(lines) * (size+6) <= 123:
            return size, lines
    return 18, [prize[i:i+27] for i in range(0, len(prize), 27)]


def _winner_panel(c, winners):
    if len(winners) == 1:
        c.avatar(winners[0], 95, 342, 102)
        c.text((232, 343), "Победитель", 28, MUTED)
        c.title((230, 414), winners[0].name, 46, ACCENT, anchor="lm", width=404, fit=True)
    elif len(winners) <= 3:
        c.text((92, 323), "Победители", 24, MUTED)
        for i, person in enumerate(winners):
            y = 410 + i*40 - (len(winners)-1)*20
            c.avatar(person, 94, y-15, 32)
            c.title((144, y), person.name, 28, ACCENT, anchor="lm", width=488, fit=True)
    else:
        c.text((92, 343), "Розыгрыш завершён", 28, MUTED)
        c.title((90, 414), "Победители", 48, ACCENT, anchor="lm")
        # A two-column extension keeps every name visible even with 75 winners.
        board = Image.new("RGB", (W, H+50+((len(winners)+1)//2)*58), INK)
        board.paste(c.image)
        c.image = board
        c.draw = ImageDraw.Draw(board)
        for i, person in enumerate(winners):
            x, y = 64+(i%2)*594, H+48+(i//2)*58
            c.title((x, y), f"{i+1:02}", 24, ACCENT, anchor="lm")
            c.title((x+55, y), person.name, 30, LIGHT, anchor="lm", width=505, fit=True)


def giveaway_card(item, now, winners=()):
    c = Canvas(scene="gift")
    c.header("РОЗЫГРЫШ" if item.round_no < 2 else f"ПЕРЕРОЗЫГРЫШ   /   {item.round_no - 1}")
    c.text((63, 135), "Приз", 28, MUTED)
    size, lines = _prize_lines(item.prize)
    for i, line in enumerate(lines):
        y = 225 + (i-(len(lines)-1)/2)*(size+6)
        c.title((60, y), line, size, width=602, fit=True, anchor="lm")
    c.panel((61, 305, 664, 481), radius=28, jade=True, opacity=185)
    if not item.round_no:
        left = max(0, item.ends-now)
        days, rem = divmod(left, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, seconds = divmod(rem, 60)
        clock = (f"{days} д  " if days else "") + f"{hours:02}:{minutes:02}:{seconds:02}"
        c.text((93, 330), "До конца", 25, MUTED)
        c.title((90, 401), clock, 58, ACCENT, anchor="lm", width=540, fit=True)
        c.bar(93, 451, 540, left/(item.ends-item.started), h=7)
    elif item.winners:
        if len(winners) != len(item.winners):
            winners = [Person(f"Участник {uid}") for uid in item.winners]
        _winner_panel(c, winners)
    else:
        c.text((93, 344), "Розыгрыш завершён", 27, MUTED)
        c.title((91, 416), "Нет участников", 49, ACCENT, anchor="lm")
    c.line((349, 517, 349, 592))
    for x, label, value in ((65, "Участников", item.entries),
                            (392, "Победителей", len(item.winners) if item.round_no else item.slots)):
        c.text((x, 514), label, 26, MUTED)
        c.title((x, 572), money(value), 43, width=235, fit=True, anchor="lm")
    c.line((62, 620, 663, 620))
    c.text((65, 649), f"ID   {item.message_id}", 23, MUTED)
    # Compress the live timer more aggressively than the permanent results.
    target = BytesIO()
    if item.round_no:
        c.image.save(target, "JPEG", quality=91, subsampling=0)
    else:
        c.image.save(target, "JPEG", quality=81, subsampling=2)
    return target.getvalue()

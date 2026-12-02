from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
from math import cos, radians, sin
from pathlib import Path
from random import Random
from threading import get_ident

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

from . import rules
from .economy import BACKGROUNDS, FRAMES

W, H = 1080, 720
INK = "#141414"
PANEL = "#242424"
LIGHT = "#eeeeee"
ACCENT = "#ffffff"
MUTED = "#b9b9b9"
LINE = "#515151"
ASSETS = Path(__file__).with_name("assets")
PROFILE_BG = {"graphite": "#232323", "paper": "#e6e6e6", "olive": "#3e3e3e"}
PROFILE_FRAME = {"acid": ACCENT, "chalk": "#c3c3c3", "copper": "#8f8f8f"}
PROFILE_FRAME_ON_PAPER = {"acid": "#282828", "chalk": "#5c5c5c", "copper": "#828282"}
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
    result.set_variation_by_axes([700 if face == "display" else 720])
    return result


@lru_cache(maxsize=1)
def grain():
    noise = Image.frombytes("L", (W, H), Random(67).randbytes(W * H))
    return noise.point([max(0, (v - 170) // 5) for v in range(256)])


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
    def __init__(self, image=None):
        self.image = Image.new("RGB", (W, H), INK) if image is None else image
        self.draw = ImageDraw.Draw(self.image)
        if image is None:
            self.rect((19, 19, W - 20, H - 20), outline="#303030")
            self.rect((24, 24, W - 25, H - 25), outline="#202020")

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

    def rect(self, box, fill=None, outline=None, width=1):
        self.draw.rectangle(box, fill=fill, outline=outline, width=width)

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.draw.ellipse(box, fill=fill, outline=outline, width=width)

    def title(self, xy, value, size=94, color=LIGHT, **kwargs):
        self.text(xy, value, size, color, face="display", **kwargs)

    def avatar(self, person, x, y, size, ring=ACCENT):
        self.ellipse((x - 5, y - 5, x + size + 5, y + size + 5), ring)
        mask = Image.new("L", (size, size))
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        try:
            avatar = Image.open(BytesIO(person.avatar or b""))
            with avatar:
                avatar = ImageOps.fit(avatar.convert("RGB"), (size, size), Image.Resampling.LANCZOS)
            self.image.paste(avatar, (x, y), mask)
        except (OSError, ValueError, Image.DecompressionBombError):
            self.ellipse((x, y, x + size, y + size), PANEL)
            initial = person.name.strip()[:1].upper() or "?"
            self.title((x + size / 2, y + size / 2), initial, int(size * 0.53), ring, anchor="mm")

    def header(self, section):
        self.rect((48, 41, 154, 82), ACCENT)
        self.title((101, 48), "СВОИ", 28, INK, anchor="mt")
        self.text((1032, 52), section, 24, LIGHT, anchor="rt")
        self.line((170, 61, 674, 61), LINE)
        for x in range(685, 714, 8):
            self.line((x, 65, x + 7, 57), MUTED, 1)

    def footer(self, person, balance):
        self.line((48, 633, 1032, 633))
        self.avatar(person, 54, 652, 37, MUTED)
        self.text((111, 660), person.name, 28, LIGHT, width=470)
        self.text((1032, 661), f"{money(balance)}  оч.", 28, ACCENT, anchor="rt", width=440, fit=True)

    def coin(self, x, y, radius, label="С", *, silver=False):
        bounds = (x - radius, y - radius, x + radius, y + radius)
        self.ellipse(tuple(v + (16 if i % 2 else 11) for i, v in enumerate(bounds)), "#080808")
        body = "#cfcfcf" if silver else "#242424"
        face = "#e8e8e8" if silver else "#151515"
        edge = "#fafafa" if silver else "#d2d2d2"
        label_tone = INK if silver else ACCENT
        self.ellipse(bounds, body, edge, 5)
        for degrees in range(0, 360, 5):
            angle = radians(degrees)
            p, q = radius - 5, radius - 16
            self.line((x + cos(angle) * p, y + sin(angle) * p,
                       x + cos(angle) * q, y + sin(angle) * q), "#565656" if silver else "#a5a5a5", 2)
        r = radius - 21
        self.ellipse((x - r, y - r, x + r, y + r), face, label_tone, 2)
        self.draw.arc((x - r + 10, y - r + 10, x + r - 10, y + r - 10), 195, 335,
                      fill="#777777" if silver else "#5d5d5d", width=2)
        self.title((x, y - radius * .12), label, int(radius * 1.08), label_tone, anchor="mm")
        self.text((x, y + radius * .48), "СВОИ", max(16, int(radius * .15)), label_tone, anchor="mm")

    def spark(self, x, y, r, color=ACCENT):
        self.line((x - r, y, x + r, y), color)
        self.line((x, y - r, x, y + r), color)
        self.ellipse((x - 3, y - 3, x + 3, y + 3), color)

    def textured(self):
        return Image.composite(Image.new("RGB", (W, H), LIGHT), self.image, grain())

    def png(self):
        target = BytesIO()
        self.textured().save(target, format="PNG", optimize=True)
        return target.getvalue()


def _image_field(c, box, *, light=False):
    x, y, right, bottom = box
    background, stroke = ("#d5d5d5", "#bcbcbc") if light else ("#222222", "#373737")
    c.rect(box, background)
    for position in range(x, right, 23):
        c.line((position, y, position, bottom), stroke, 1)
    for position in range(y, bottom, 23):
        c.line((x, position, right, position), stroke, 1)
    for dx, dy in ((x + 14, y + 14), (right - 14, y + 14), (x + 14, bottom - 14),
                   (right - 14, bottom - 14)):
        c.spark(dx, dy, 7, INK if light else MUTED)


def _hub(c, d):
    c.header("ЭКОНОМИКА")
    _image_field(c, (566, 104, 1031, 610), light=True)
    c.coin(798, 358, 185, silver=True)
    c.title((47, 131), "ЭКОНОМИКА", 80, width=502, fit=True)
    c.text((52, 257), "Ваш баланс", 30, MUTED)
    c.title((47, 308), money(d.balance), 115, width=497, fit=True)
    c.line((49, 477, 522, 477), LINE)
    c.text((53, 518), "Ежедневка  /  Рейтинг", 33)
    c.text((53, 565), "Профиль  /  Брак  /  Игры", 29, MUTED)


def _balance(c, d):
    c.header("КОШЕЛЁК")
    c.rect((48, 108, 1032, 609), LIGHT)
    for x in range(794, 1032, 12):
        c.line((x, 111, x, 608), "#d8d8d8", 1)
    c.avatar(d.owner, 83, 148, 88, INK)
    c.title((197, 149), d.owner.name, 49, INK, width=561)
    c.text((200, 218), "Личный счёт", 25, "#505050")
    c.line((84, 279, 992, 279), "#ababab")
    c.text((87, 318), "ДОСТУПНО", 30, "#505050")
    c.title((82, 376), money(d.balance), 143, INK, width=729, fit=True)
    c.text((988, 556), "ИГРОВЫЕ ОЧКИ", 21, "#505050", anchor="rt")


def _daily(c, d):
    c.header("ЕЖЕДНЕВКА")
    data = d.session.state
    c.rect((48, 108, 469, 609), LIGHT)
    c.rect((485, 108, 1032, 609), PANEL, LINE)
    c.text((79, 146), "ЕЖЕДНЕВНАЯ НАГРАДА", 25, INK)
    if data["reward"]:
        c.title((79, 258), signed(data["reward"]), 112, INK, width=351, fit=True)
        c.text((84, 536), "ОЧКИ НАЧИСЛЕНЫ", 26, INK)
    else:
        c.title((79, 258), money(d.config.daily_reward), 112, INK, width=351, fit=True)
        c.text((84, 536), "НАГРАДА ПОЛУЧЕНА", 26, INK)
    c.spark(973, 160, 24)
    c.text((528, 254), "До следующей выдачи", 29, MUTED)
    c.title((524, 326), remaining(data["due"] - d.now), 74, width=470, fit=True)


def _leaderboard(c, d):
    c.header("РЕЙТИНГ")
    c.title((48, 105), "ТОП СЕРВЕРА", 57)
    c.text((1032, 137), "ПО БАЛАНСУ", 23, MUTED, anchor="rt")
    if not d.ranking:
        c.text((52, 239), "Пока нет участников", 38, MUTED)
    for rank, (person, balance) in enumerate(d.ranking, 1):
        y = 185 + (rank - 1) * 54
        foreground = INK if rank == 1 else LIGHT
        c.rect((48, y, 1032, y + 49), LIGHT if rank == 1 else PANEL)
        c.title((67, y + 7), f"{rank:02}", 28, foreground)
        c.avatar(person, 124, y + 10, 28, foreground if rank == 1 else LINE)
        c.text((174, y + 10), person.name, 26, foreground, width=538)
        c.text((1007, y + 10), money(balance), 27, foreground, anchor="rt", width=256, fit=True)


def _profile(c, d):
    settings = d.session.kind == "settings"
    c.header("ОФОРМЛЕНИЕ ПРОФИЛЯ" if settings else "ПРОФИЛЬ")
    style = d.account["style"]
    paper = style["background"] == "paper"
    bg = PROFILE_BG[style["background"]]
    ring = (PROFILE_FRAME_ON_PAPER if paper else PROFILE_FRAME)[style["frame"]]
    fg = INK if paper else LIGHT
    c.rect((48, 107, 1032, 608), bg, ring, 3)
    c.rect((48, 107, 303, 608), INK if paper else "#101010")
    for x in range(55, 295, 17):
        c.line((x, 112, x, 603), "#313131", 1)
    c.avatar(d.subject or d.owner, 92, 176, 167, LIGHT if paper else ring)
    c.title((333, 149), (d.subject or d.owner).name, 62, fg, width=660)
    c.text((336, 245), f"{money(d.account['balance'])}  оч.", 35, fg, width=645, fit=True)
    c.text((336, 301), f"В браке  ·  {d.other.name}" if d.other else "Вне брака", 27, fg, width=640)
    c.line((330, 370, 997, 370), ring)
    if settings:
        c.text((334, 416), f"Рамка  ·  {FRAMES[style['frame']]}", 37, fg)
        c.text((334, 485), f"Фон  ·  {BACKGROUNDS[style['background']]}", 37, fg)
        return
    c.text((334, 391), "ПОБЕДЫ / ИГРЫ", 22, fg)
    for index, (key, name) in enumerate(rules.GAMES.items()):
        x = 334 + index * 164
        stats = d.account["stats"].get(key, {})
        c.text((x, 457), name, 23, fg)
        c.title((x, 496), f"{stats.get('won', 0)} / {stats.get('played', 0)}", 45, fg, width=152, fit=True)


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
    c.title((540, 108), title, 66, anchor="mt", width=940, fit=True)
    c.text((540, 199), sub, 29, MUTED, anchor="mt", width=914)
    if d.other:
        c.rect((48, 258, 530, 580), PANEL, LINE)
        c.rect((550, 258, 1032, 580), LIGHT)
        c.line((92, 402, 988, 402), "#7b7b7b", 1)
        for x, person, tone in ((276, d.owner, LIGHT), (805, d.other, INK)):
            c.avatar(person, x - 79, 301, 158, tone)
            c.text((x, 496), person.name, 33, tone, width=392, anchor="mt")
        for box in ((487, 366, 552, 431), (529, 366, 594, 431)):
            c.ellipse(box, INK, LIGHT, 5)
        c.draw.arc((487, 366, 552, 431), 278, 356, fill=LIGHT, width=5)
    else:
        c.rect((48, 258, 1032, 580), PANEL, LINE)
        c.avatar(d.owner, 462, 311, 156)
        c.text((540, 502), d.owner.name, 33, anchor="mt", width=756)
    if code == "proposal":
        c.text((540, 590), f"Осталось  {remaining(session.expires_at - d.now)}", 22, MUTED, anchor="mt")


def _casino(c, d):
    c.header("ИГРЫ")
    c.title((48, 101), "ИГРОВОЙ ЗАЛ", 73)
    labels = {"coin": "Орёл или решка", "mines": "Поле из 16 клеток",
              "roulette": "Европейское колесо", "blackjack": "Против дилера"}
    for index, (key, title) in enumerate(rules.GAMES.items()):
        x, y = 48 + (index % 2) * 499, 225 + (index // 2) * 191
        bright = index in (0, 3)
        tone = INK if bright else LIGHT
        c.rect((x, y, x + 485, y + 174), LIGHT if bright else PANEL, LINE, 2)
        c.title((x + 26, y + 22), title.upper(), 46, tone, width=360)
        c.text((x + 28, y + 109), labels[key], 24, tone)
        mark = {"coin": "×2", "mines": "4×4", "roulette": "0–36", "blackjack": "21"}[key]
        c.ellipse((x + 372, y + 44, x + 457, y + 129), outline=tone, width=2)
        c.title((x + 415, y + 84), mark, 32, tone, anchor="mm")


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
    c.header("СТАВКА И ПРАВИЛА")
    c.title((48, 111), rules.GAMES[s.kind].upper(), 78)
    choice = _choice(d)
    if choice:
        c.text((52, 222), choice, 33, ACCENT)
    details = {
        "coin": (("Шансы", "50 / 50"), ("Угадали", "×2"), ("Ошибка", "×0")),
        "mines": ((f"Мины на поле 4×4", str(d.config.mines)), ("Безопасная клетка", "×1 / P"), ("Попадание на мину", "×0")),
        "roulette": (("Цвет / чётность", "×2"), ("Точное число", "×36"), ("Проигрыш", "×0")),
        "blackjack": (("Победа / натуральный", "×2 / ×2,5"), ("Ничья", "×1"), ("Проигрыш", "×0")),
    }
    notes = {
        "coin": "Выигрыш включает возврат ставки.",
        "mines": "P — шанс пережить все открытия. Выплата округляется вниз.",
        "roulette": "Ноль выигрывает только на точном числе 0.",
        "blackjack": "Дилер стоит на любых 17. Выплата округляется вниз.",
    }
    for i, (label, value) in enumerate(details[s.kind]):
        y = 300 + i * 66
        c.rect((49, y, 650, y + 57), PANEL)
        c.text((63, y + 14), label, 28)
        c.text((633, y + 13), value, 30, ACCENT, anchor="rt")
    c.rect((675, 116, 1031, 511), LIGHT)
    for x in range(692, 1020, 14):
        c.line((x, 459, x, 484), "#7d7d7d", 3 if x % 3 else 1)
    c.text((708, 148), "ВАША СТАВКА", 25, INK)
    c.title((704, 221), "—" if s.stake is None else money(s.stake), 83, INK, width=294, fit=True)
    c.text((708, 359), "ДИАПАЗОН", 21, "#555555")
    c.text((708, 403), f"{money(d.config.min_bet)} – {money(d.config.max_bet)}", 27, INK, width=286, fit=True)
    c.text((51, 544), notes[s.kind], 28, width=980)
    if s.kind != "coin":
        c.text((51, 589), "Выплата включает возврат ставки при выигрыше.", 22, MUTED, width=980)


def _result(c, d, x=593, y=143, width=437):
    result = d.session.result
    code = result["code"]
    won = code in GOOD_RESULTS
    mark = "+" if won else "×" if code in BAD_RESULTS else "="
    panel, color, subdued = (LIGHT, INK, "#505050") if won else (PANEL, LIGHT, MUTED)
    c.rect((x, y, x + width, y + 399), panel, LINE, 2)
    c.rect((x + 23, y + 26, x + 62, y + 63), color)
    c.text((x + 42, y + 43), mark, 23, panel, anchor="mm")
    c.title((x + 76, y + 29), CODES[code], 38, color, width=width - 99, fit=True)
    c.text((x + 24, y + 108), "ЧИСТОЕ ИЗМЕНЕНИЕ", 22, subdued)
    c.title((x + 22, y + 149), signed(result["net"]), 80, color, width=width - 45, fit=True)
    c.text((x + 25, y + 253), f"Выплата  {money(result['payout'])}", 27, subdued, width=width - 47, fit=True)
    c.line((x + 24, y + 303, x + width - 24, y + 303), LINE)
    c.text((x + 25, y + 319), "НОВЫЙ БАЛАНС", 23, subdued)
    if result["timed_out"]:
        c.text((x + width - 24, y + 323), "ТАЙМ-АУТ", 17, subdued, anchor="rt")
    c.text((x + 25, y + 352), money(result["balance"]), 34, color, width=width - 48, fit=True)


def _coin(c, d):
    s = d.session
    final = s.result is not None
    c.header("МОНЕТКА  /  50 НА 50")
    landed = s.state.get("landed") if final else None
    _image_field(c, (48, 106, 563, 608), light=True)
    c.coin(306, 340, 167, "II" if landed == "tails" else "С", silver=landed != "tails")
    c.title((305, 535), rules.SIDES[landed].upper() if landed else "МОНЕТКА", 47, INK, anchor="mt")
    if final:
        _result(c, d)
        label = f"{rules.SIDES[s.state['choice']]}  /  " if s.state.get("choice") else ""
        c.text((597, 574), f"{label}Ставка  {money(s.stake)}", 28, MUTED, width=424, fit=True)
    else:
        c.title((591, 186), "БРОСОК", 93)
        c.text((595, 334), f"Выбор  ·  {_choice(d)}", 34)
        c.text((595, 411), f"Ставка  {money(s.stake)}", 32, width=426, fit=True)
        c.text((595, 479), "Победа  ×2", 28, MUTED)


def _mines(c, d):
    s = d.session
    final = s.result is not None
    opened, mines = s.state.get("opened", []), s.state.get("mines", [])
    c.header("БОМБОЧКИ  /  4 × 4")
    c.rect((48, 105, 566, 609), "#0e0e0e", "#6a6a6a", 2)
    for index in range(4):
        c.text((150 + index * 112, 121), str(index + 1), 22, MUTED, anchor="mt")
        c.text((69, 195 + index * 111), "ABCD"[index], 23, MUTED, anchor="mm")
    for index in range(16):
        row, col = divmod(index, 4)
        x, y = 100 + col * 112, 145 + row * 111
        is_mine, is_safe = final and index in mines, index in opened
        bg = "#151515" if is_mine else LIGHT if is_safe else "#303030"
        edge = LIGHT if is_mine else "#c5c5c5" if is_safe else "#545454"
        c.rect((x, y, x + 101, y + 101), bg, edge, 4 if s.state.get("hit") == index else 2)
        c.text((x + 9, y + 9), rules.coordinate(index), 20, INK if is_safe else MUTED)
        if is_mine:
            c.line((x + 36, y + 44, x + 66, y + 74), LIGHT, 5)
            c.line((x + 66, y + 44, x + 36, y + 74), LIGHT, 5)
        elif is_safe:
            c.draw.polygon(((x + 51, y + 42), (x + 67, y + 59), (x + 51, y + 76),
                            (x + 35, y + 59)), outline=INK, width=4)
        else:
            c.ellipse((x + 47, y + 55, x + 55, y + 63), MUTED)
    if final:
        _result(c, d)
        c.text((597, 575), f"Ставка  {money(s.stake)}", 28, MUTED, width=421, fit=True)
        return
    c.title((586, 133), "БОМБОЧКИ", 67)
    c.text((590, 233), f"Мины  {len(mines)}   /   Открыто  {len(opened)}", 28, MUTED)
    a, b = rules.mines_ratio(len(mines), len(opened))
    c.title((587, 293), f"×{a / b:.3f}".rstrip("0").rstrip(".").replace(".", ","), 79)
    if opened:
        c.rect((590, 418, 1030, 519), LIGHT)
        c.text((607, 432), "МОЖНО ЗАБРАТЬ", 23, INK)
        c.text((607, 470), money(rules.mines_payout(s.stake, len(mines), len(opened))),
               34, INK, width=396, fit=True)
    else:
        c.text((590, 444), "Откройте первую клетку", 29, width=431)
    c.text((590, 559), f"Ставка  {money(s.stake)}", 28, MUTED, width=433, fit=True)


WHEEL_CENTER = (303, 351)
WHEEL_RADIUS = 222
POCKET_DEGREES = 360 / len(rules.WHEEL)
POCKET_COLORS = {"black": "#292929", "red": "#9e3936", "green": "#347951"}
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
        draw.text((r + 190 * cos(theta), r + 190 * sin(theta)), str(number),
                  fill=LIGHT, font=font(19, "display"), anchor="mm")
    draw.ellipse((63, 63, r * 2 - 63, r * 2 - 63), fill="#242424", outline="#9b9b9b", width=2)
    for i in range(24):
        theta = radians(i * 15)
        draw.line((r + 151 * cos(theta), r + 151 * sin(theta),
                   r + 135 * cos(theta), r + 135 * sin(theta)), fill="#535353", width=2)
    draw.ellipse((101, 101, r * 2 - 101, r * 2 - 101), fill=INK, outline="#646464", width=3)
    return plate


def _roul_background(c, d):
    s = d.session
    c.header("ЕВРОПЕЙСКАЯ РУЛЕТКА")
    _image_field(c, (48, 105, 557, 609))
    x, y = WHEEL_CENTER
    r = WHEEL_RADIUS
    c.ellipse((x - r - 17, y - r - 17, x + r + 17, y + r + 17),
              "#101010", "#a9a9a9", 2)
    if s.result:
        _result(c, d)
        choice = _choice(d) if s.state else ""
        line = "  /  ".join(filter(None, (choice, f"Ставка  {money(s.stake)}")))
        c.text((598, 575), line, 28, MUTED, width=425, fit=True)
    else:
        c.title((590, 167), "КОЛЕСО", 93)
        c.title((591, 277), "ВРАЩАЕТСЯ", 68)
        c.line((594, 400, 1031, 400), LINE)
        c.text((596, 437), _choice(d), 33, width=433, fit=True)
        c.text((596, 504), f"Ставка  {money(s.stake)}", 27, MUTED, width=433, fit=True)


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
        c.title((x, y - 25), landed, 103, anchor="mm")
        c.text((x, y + 61), SECTOR_NAMES[rules.roulette_color(landed)], 23, MUTED, anchor="mm")
    else:
        c.title((x, y - 4), "СВОИ", 52, anchor="mm")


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
    base = Canvas()
    _roul_background(base, data)
    base.footer(data.owner, data.balance)
    frames = []
    palette = None
    for i in range(count + 1):
        p = i / count
        eased = 1 - (1 - p) ** 2.5
        frame = Canvas(base.image.copy())
        _wheel(frame, distance * eased % 360, -90 - 1080 * (1 - p) ** 2,
               number if i == count else None)
        if i == count:
            frame.rect((587, 163, 1031, 396), INK)
            frame.title((590, 167), "КОЛЕСО", 93)
            frame.title((591, 277), "ОСТАНОВИЛОСЬ", 60, width=438, fit=True)
        scaled = frame.textured().resize((810, 540), Image.Resampling.LANCZOS)
        if palette is None:
            palette = _gif_palette(scaled)
        frames.append(scaled.quantize(palette=palette, dither=Image.Dither.NONE))
    out = BytesIO()
    frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:],
                   duration=[frame_ms] * count + [hold], optimize=True, disposal=1)
    return out.getvalue()


def _card(c, x, y, card):
    if card is None:
        c.rect((x, y, x + 94, y + 130), "#101010", ACCENT, 2)
        c.rect((x + 8, y + 8, x + 86, y + 122), outline="#767676", width=1)
        for offset in range(13, 75, 12):
            c.line((x + offset, y + 11, x + offset, y + 121), "#444444", 1)
        c.rect((x + 12, y + 46, x + 82, y + 83), INK)
        c.title((x + 47, y + 64), "СВОИ", 24, ACCENT, anchor="mm")
        return
    suit, rank = card[-1], card[:-1]
    color = "#444444" if suit in "HD" else INK
    c.rect((x, y, x + 94, y + 130), LIGHT, "#cccccc", 2)
    c.line((x + 11, y + 112, x + 82, y + 112), "#aaaaaa", 1)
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
    c.rect((48, 106, 566, 610), "#080808", "#757575", 2)
    c.rect((58, 116, 555, 600), "#272727", "#545454", 1)
    c.draw.arc((120, 144, 495, 540), 179, 360, fill="#3b3b3b", width=3)
    for i, (label, hand) in enumerate((("ДИЛЕР", dealer), ("ИГРОК", player))):
        y = 131 + i * 233
        visible = hand if final or i == 1 else hand[:1]
        total = rules.hand_total(visible)[0] if visible else "—"
        if not final and i == 0:
            total = f"{total} + ?"
        c.text((76, y + 6), label, 26, MUTED)
        c.rect((420, y, 535, y + 38), LIGHT)
        c.text((520, y + 6), total, 27, INK, anchor="rt")
        cards = hand if final or i == 1 else [hand[0], None]
        step = min(110, 363 // max(1, len(cards) - 1))
        for index, card in enumerate(cards):
            _card(c, 75 + index * step, y + 56, card)
        if i == 0:
            c.line((75, y + 211, 534, y + 211))
    if final:
        _result(c, d)
        c.text((599, 575), f"Ставка  {money(s.stake)}", 28, MUTED, width=423, fit=True)
    else:
        c.rect((590, 108, 1032, 361), LIGHT)
        c.title((613, 149), "ВАШ ХОД", 89, INK, width=402, fit=True)
        c.text((615, 281), f"Ставка  {money(s.stake)}", 34, INK, width=398, fit=True)
        c.text((595, 422), "Взять карту или остановиться", 27, width=431)
        c.text((595, 490), "Дилер стоит на любых 17", 27, MUTED)


SCREENS = {"hub": _hub, "balance": _balance, "daily": _daily, "top": _leaderboard, "marriage": _marriage,
           "profile": _profile, "settings": _profile, "proposal": _marriage, "divorce": _marriage,
           "casino": _casino, "coin": _coin, "mines": _mines, "roulette": _roulette, "blackjack": _blackjack}


def render(data: RenderData):
    c = Canvas()
    draw = _bet if data.session.status == "draft" else SCREENS[data.session.kind]
    draw(c, data)
    balance = data.balance
    if data.session.kind == "daily":
        balance = data.session.state["balance"]
    elif data.session.kind in rules.GAMES and data.session.result:
        balance = data.session.result["balance"]
    c.footer(data.owner, balance)
    return c.png()

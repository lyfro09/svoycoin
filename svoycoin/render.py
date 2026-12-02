from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
from math import cos, radians, sin
from pathlib import Path
from random import Random
from threading import get_ident

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import rules
from .economy import BACKGROUNDS, FRAMES

W, H = 1080, 720
INK = "#141414"
PANEL = "#242424"
LIGHT = "#eeeeee"
ACCENT = "#ffffff"
MUTED = "#b9b9b9"
LINE = "#515151"
DANGER = "#c5c5c5"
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
    def __init__(self):
        self.image = Image.new("RGB", (W, H), INK)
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
        self.rect((0, 0, 15, H), ACCENT)
        self.text((48, 34), "КЛУБ 67  /  СВОЙCOIN", 24, ACCENT)
        self.text((1032, 34), section, 24, MUTED, anchor="rt")
        self.line((48, 73, 1032, 73))

    def footer(self, person, balance):
        self.line((48, 640, 1032, 640))
        self.avatar(person, 54, 654, 39)
        self.text((111, 661), person.name, 28, LIGHT, width=470)
        self.text((1032, 661), f"{money(balance)}  СВОЙcoin", 28, ACCENT, anchor="rt", width=450, fit=True)

    def coin(self, x, y, radius, label="67", edge=ACCENT):
        outer = (x - radius, y - radius, x + radius, y + radius)
        self.ellipse(tuple(v + (16 if i % 2 else 13) for i, v in enumerate(outer)), "#0a0a0a")
        self.ellipse(outer, "#303030", edge, 5)
        for degrees in range(0, 360, 6):
            angle = radians(degrees)
            p, q = radius - 7, radius - 19
            self.line((x + cos(angle) * p, y + sin(angle) * p,
                       x + cos(angle) * q, y + sin(angle) * q), edge, 2)
        r = radius - 27
        self.ellipse((x - r, y - r, x + r, y + r), "#1a1a1a", edge, 2)
        self.title((x, y - radius * .14), label, int(radius * 1.17), edge, anchor="mm")
        self.text((x, y + radius * .45), "СВОЙCOIN", max(16, int(radius * .15)), edge, anchor="mm")

    def spark(self, x, y, r, color=ACCENT):
        self.line((x - r, y, x + r, y), color)
        self.line((x, y - r, x, y + r), color)
        self.ellipse((x - 3, y - 3, x + 3, y + 3), color)

    def png(self):
        textured = Image.composite(Image.new("RGB", (W, H), LIGHT), self.image, grain())
        target = BytesIO()
        textured.save(target, format="PNG", optimize=True)
        return target.getvalue()


def _hub(c, d):
    c.header("ЭКОНОМИКА СЕРВЕРА")
    for x in (565, 645, 725, 805, 885, 965):
        c.line((x, 102, x, 609), "#363636", 1)
    for y in range(118, 620, 69):
        c.line((538, y, 1030, y), "#363636", 1)
    c.spark(563, 119, 10)
    c.spark(1015, 592, 10)
    c.coin(790, 347, 203)
    c.title((47, 134), "СВОЙ", 164)
    c.title((46, 315), "COIN", 164, ACCENT)
    c.text((54, 510), "Баланс  /  Награды", 33)
    c.text((54, 558), "Рейтинг  /  Брак  /  Игры", 33, MUTED)


def _balance(c, d):
    c.header("КОШЕЛЁК")
    c.avatar(d.owner, 86, 145, 161)
    c.text((282, 181), d.owner.name, 45, width=708)
    c.text((282, 241), "Текущий баланс", 35, MUTED)
    c.rect((48, 352, 1032, 599), "#2b2b2b", "#747474", 2)
    size = 136 if d.balance < 10**10 else 104
    c.title((80, 383), money(d.balance), size, ACCENT)
    c.text((1000, 549), "СВОЙcoin", 29, anchor="rt")


def _daily(c, d):
    c.header("ЕЖЕДНЕВНАЯ НАГРАДА")
    data = d.session.state
    c.rect((48, 119, 1032, 589), "#272727", "#646464", 2)
    if data["reward"]:
        c.text((84, 166), "Награда начислена", 47)
        c.title((80, 240), signed(data["reward"]), 135 if data["reward"] < 10**10 else 94, ACCENT)
        c.text((84, 450), "До следующей награды", 29, MUTED)
        c.text((84, 496), remaining(data["due"] - d.now), 38)
    else:
        c.text((84, 181), "Награда уже получена", 45)
        c.title((80, 287), remaining(data["due"] - d.now), 90, ACCENT)
        c.text((84, 455), f"Размер награды  ·  {money(d.config.daily_reward)}", 32, MUTED)
    c.spark(982, 527, 18)
    c.spark(947, 161, 17)


def _leaderboard(c, d):
    c.header("РЕЙТИНГ СЕРВЕРА")
    c.title((48, 98), "ТОП ПО БАЛАНСУ", 60)
    if not d.ranking:
        c.text((55, 231), "Пока нет участников", 38, MUTED)
    for rank, (person, balance) in enumerate(d.ranking, 1):
        y = 187 + (rank - 1) * 55
        c.rect((48, y, 1032, y + 50), "#383838" if rank == 1 else PANEL)
        c.text((69, y + 10), f"{rank:02}", 25, ACCENT if rank == 1 else MUTED)
        c.avatar(person, 126, y + 10, 30, ACCENT if rank == 1 else LINE)
        c.text((176, y + 9), person.name, 29, width=550)
        c.text((1010, y + 9), money(balance), 29, ACCENT if rank == 1 else LIGHT, anchor="rt")


def _profile(c, d):
    settings = d.session.kind == "settings"
    c.header("НАСТРОЙКИ ПРОФИЛЯ" if settings else "ПРОФИЛЬ УЧАСТНИКА")
    style = d.account["style"]
    paper = style["background"] == "paper"
    bg = PROFILE_BG[style["background"]]
    ring = (PROFILE_FRAME_ON_PAPER if paper else PROFILE_FRAME)[style["frame"]]
    fg = INK if paper else LIGHT
    c.rect((48, 112, 1032, 606), bg)
    c.rect((48, 112, 1032, 606), outline=ring, width=3)
    c.rect((48, 112, 1032, 125), ring)
    c.avatar(d.subject or d.owner, 85, 163, 183, ring)
    c.title((305, 162), (d.subject or d.owner).name, 62, fg, width=694)
    c.text((308, 257), f"{money(d.account['balance'])}  СВОЙcoin", 34, fg, width=690)
    c.text((308, 306), f"В браке  ·  {d.other.name}" if d.other else "Вне брака", 29, fg, width=690)
    c.line((83, 380, 997, 380), ring)
    if settings:
        c.text((85, 410), f"Рамка  ·  {FRAMES[style['frame']]}", 37, fg)
        c.text((85, 473), f"Фон  ·  {BACKGROUNDS[style['background']]}", 37, fg)
        c.text((85, 548), "Выберите оформление в меню под карточкой", 24, fg)
        return
    c.text((84, 403), "ПОБЕДЫ / ИГРЫ", 23, fg)
    for index, (key, name) in enumerate(rules.GAMES.items()):
        x = 85 + index * 229
        stats = d.account["stats"].get(key, {})
        c.text((x, 451), name, 25, fg)
        c.title((x, 488), f"{stats.get('won', 0)} / {stats.get('played', 0)}", 52, fg, width=210)


def _marriage(c, d):
    session = d.session
    code = (session.result or {}).get("code", session.kind)
    values = {
        "proposal": ("ПРЕДЛОЖЕНИЕ", "Предложение ждёт ответа", ACCENT),
        "accepted": ("В БРАКЕ", "Предложение принято", ACCENT),
        "declined": ("ОТКЛОНЕНО", "Предложение отклонено", DANGER),
        "expired": ("ВРЕМЯ ВЫШЛО", "Срок предложения истёк", MUTED),
        "unavailable": ("ПРЕДЛОЖЕНИЕ ЗАКРЫТО", "Один из участников уже в браке", DANGER),
        "divorce": ("РАЗВОД", "Подтвердите расторжение брака", DANGER),
        "divorced": ("БРАК РАСТОРГНУТ", "Развод подтверждён", DANGER),
        "cancelled": ("РАЗВОД ОТМЕНЁН", "Брак сохранён", MUTED),
        "single": ("ВНЕ БРАКА", "У вас нет действующего брака", MUTED),
        "marriage": ("БРАК", "Выберите участника под карточкой", ACCENT),
        "married": ("В БРАКЕ", "Текущий брак", ACCENT),
    }
    if code == "marriage" and d.other:
        code = "married"
    title, sub, color = values[code]
    c.header("БРАК / КЛУБ 67")
    c.title((540, 99), title, 69, color, anchor="mt")
    c.text((540, 202), sub, 31, LIGHT, anchor="mt")
    c.line((75, 374, 1005, 374), LINE, 2)
    if d.other:
        for x, person in [(167, d.owner), (737, d.other)]:
            c.avatar(person, x, 284, 176, color)
            c.text((x + 88, 496), person.name, 36, LIGHT, width=383, anchor="mt")
        ring_x = ((503, 344, 555, 396), (532, 344, 584, 396))
        for box in ring_x:
            c.ellipse(box, INK, color, 5)
        c.draw.arc(ring_x[0], 275, 345, fill=color, width=5)
    else:
        c.avatar(d.owner, 452, 284, 176, color)
    if code == "proposal":
        c.text((540, 561), f"Осталось  {remaining(session.expires_at - d.now)}", 26, MUTED, anchor="mt")


def _casino(c, d):
    c.header("ИГРОВОЙ ЗАЛ")
    c.title((48, 105), "ВЫБЕРИ ИГРУ", 82)
    labels = {"coin": "Орёл или решка", "mines": "Поле из 16 клеток",
              "roulette": "Европейское колесо", "blackjack": "Игра против дилера"}
    for index, (key, title) in enumerate(rules.GAMES.items()):
        x = 48 + (index % 2) * 500
        y = 242 + (index // 2) * 181
        c.rect((x, y, x + 484, y + 159), PANEL, LINE, 2)
        c.rect((x, y, x + 8, y + 159), ACCENT)
        c.title((x + 28, y + 19), title.upper(), 46)
        c.text((x + 29, y + 102), labels[key], 25, MUTED)
        mark = {"coin": "×2", "mines": "4×4", "roulette": "0–36", "blackjack": "21"}[key]
        c.text((x + 447, y + 29), mark, 27, ACCENT, anchor="rt")


def _bet(c, d):
    s = d.session
    c.header("СТАВКА И ПРАВИЛА")
    c.title((48, 114), rules.GAMES[s.kind].upper(), 84)
    choice = _choice(d)
    if choice:
        c.text((51, 238), choice, 35, ACCENT)
    details = {
        "coin": (("Шансы", "50 / 50"), ("Угадали", "×2"), ("Ошибка", "×0")),
        "mines": ((f"Мины на поле 4×4", str(d.config.mines)), ("Безопасная клетка", "×1 / P"), ("Попадание на мину", "×0")),
        "roulette": (("Цвет / чётность", "×2"), ("Точное число", "×36"), ("Проигрыш", "×0")),
        "blackjack": (("Победа / натуральный", "×2 / ×2,5"), ("Ничья", "×1"), ("Проигрыш", "×0")),
    }
    notes = {
        "coin": "Победа удваивает ставку с её возвратом.",
        "mines": "P — шанс пережить все открытия. Выплата округляется вниз.",
        "roulette": "Ноль выигрывает только на точном числе 0.",
        "blackjack": "Дилер стоит на любых 17. Выплата округляется вниз.",
    }
    for i, (label, value) in enumerate(details[s.kind]):
        y = 323 + i * 62
        c.line((49, y, 653, y))
        c.text((49, y + 15), label, 28)
        c.text((649, y + 15), value, 30, ACCENT, anchor="rt")
    c.rect((690, 134, 1031, 494), "#2e2e2e", LINE, 2)
    c.text((719, 163), "СТАВКА", 28, MUTED)
    c.title((720, 223), "—" if s.stake is None else money(s.stake), 78, ACCENT, width=284, fit=True)
    c.text((720, 349), "ДОПУСТИМЫЙ ДИАПАЗОН", 19, MUTED)
    c.text((720, 393), f"{money(d.config.min_bet)} – {money(d.config.max_bet)}", 27, width=285, fit=True)
    c.text((49, 543), notes[s.kind], 29, width=980)
    c.text((49, 590), "Выплаты указаны с учётом возврата ставки при выигрыше.", 22, MUTED, width=980)


def _choice(d):
    s = d.session
    choice = s.state.get("choice")
    if s.kind == "coin":
        return f"Выбор  ·  {rules.SIDES[choice]}" if choice else "Выберите сторону"
    if s.kind == "roulette":
        if choice == "number":
            return f"Номер  ·  {s.state['number']}" if s.state.get("number") is not None else "Введите номер в форме ставки"
        return f"Выбор  ·  {rules.ROULETTE_BETS[choice]}" if choice else "Выберите вид ставки"
    return ""


def _result(c, d, x=593, y=171, width=437):
    s = d.session
    result = s.result
    code = result["code"]
    color, mark = (ACCENT, "+") if code in GOOD_RESULTS else (DANGER, "×") if code in BAD_RESULTS else (LIGHT, "=")
    c.rect((x, y, x + width, y + 394), "#262626", LINE, 2)
    c.rect((x, y, x + 7, y + 394), color)
    c.title((x + 27, y + 30), f"{mark}  {CODES[code]}", 43, color, width=width - 51, fit=True)
    c.text((x + 28, y + 109), "ЧИСТОЕ ИЗМЕНЕНИЕ", 24, MUTED)
    c.title((x + 27, y + 146), signed(result["net"]), 78, color, width=width - 55, fit=True)
    c.text((x + 28, y + 245), f"Выплата  {money(result['payout'])}", 27, width=width - 45, fit=True)
    c.line((x + 28, y + 299, x + width - 25, y + 299))
    c.text((x + 28, y + 317), "НОВЫЙ БАЛАНС", 23, MUTED)
    if result["timed_out"]:
        c.text((x + width - 26, y + 320), "ТАЙМ-АУТ", 19, MUTED, anchor="rt")
    c.text((x + width - 26, y + 352), money(result["balance"]), 32, LIGHT, anchor="rt", width=width - 50, fit=True)


def _coin(c, d):
    s = d.session
    final = s.result is not None
    c.header("МОНЕТКА  /  50 НА 50")
    landed = s.state.get("landed") if final else None
    c.coin(296, 324, 185, "67" if landed != "tails" else "II")
    c.title((296, 540), rules.SIDES[landed].upper() if landed else "МОНЕТКА", 57, anchor="mt")
    if final:
        _result(c, d)
        label = f"{rules.SIDES[s.state['choice']]}  /  " if s.state.get("choice") else ""
        c.text((602, 589), f"{label}Ставка  {money(s.stake)}", 29, MUTED, width=416, fit=True)
    else:
        c.title((580, 199), "БРОСОК", 93)
        c.text((583, 341), _choice(d), 35, ACCENT)
        c.text((583, 411), f"Ставка  {money(s.stake)}", 32, width=430)
        c.text((583, 479), "Победа  ×2", 28, MUTED)


def _mines(c, d):
    s = d.session
    final = s.result is not None
    opened, mines = s.state.get("opened", []), s.state.get("mines", [])
    c.header("БОМБОЧКИ  /  4 × 4")
    for index in range(4):
        c.text((148 + index * 111, 101), str(index + 1), 24, MUTED, anchor="mt")
        c.text((62, 182 + index * 111), "ABCD"[index], 24, MUTED, anchor="mm")
    for index in range(16):
        row, col = divmod(index, 4)
        x, y = 96 + col * 111, 129 + row * 111
        is_mine, is_safe = final and index in mines, index in opened
        bg = "#545454" if is_mine else "#3c3c3c" if is_safe else PANEL
        edge = DANGER if is_mine else ACCENT if is_safe else LINE
        c.rect((x, y, x + 102, y + 102), bg, edge, 3 if s.state.get("hit") == index else 2)
        c.text((x + 10, y + 10), rules.coordinate(index), 21, LIGHT if is_mine or is_safe else MUTED)
        if is_mine:
            c.line((x + 39, y + 44, x + 64, y + 69), DANGER, 5)
            c.line((x + 64, y + 44, x + 39, y + 69), DANGER, 5)
        elif is_safe:
            c.draw.polygon(((x + 52, y + 38), (x + 68, y + 57), (x + 52, y + 76),
                            (x + 36, y + 57)), outline=ACCENT, width=4)
        else:
            c.ellipse((x + 47, y + 53, x + 55, y + 61), MUTED)
    if final:
        _result(c, d)
        c.text((601, 589), f"Ставка  {money(s.stake)}", 29, MUTED, width=416, fit=True)
    else:
        c.title((587, 146), "БОМБОЧКИ", 68)
        c.text((590, 249), f"Мины  {len(mines)}   /   Открыто  {len(opened)}", 28, MUTED)
        a, b = rules.mines_ratio(len(mines), len(opened))
        c.title((587, 313), f"×{a / b:.3f}".rstrip("0").rstrip(".").replace(".", ","), 79, ACCENT)
        if opened:
            c.text((590, 428), "МОЖНО ЗАБРАТЬ", 24, MUTED)
            c.text((590, 467), money(rules.mines_payout(s.stake, len(mines), len(opened))),
                   38, LIGHT, width=434, fit=True)
        else:
            c.text((590, 433), "Откройте первую клетку", 30, width=434)
        c.text((590, 550), f"Ставка  {money(s.stake)}", 29, MUTED, width=434, fit=True)


def _roulette(c, d):
    s = d.session
    final = s.result is not None
    landed = s.state.get("landed") if final else None
    c.header("РУЛЕТКА  /  0–36")
    x, y, r = 306, 346, 218
    colors = {"black": "#272727", "red": "#843f36", "green": "#426048"}
    c.ellipse((x - r - 9, y - r - 9, x + r + 9, y + r + 9), "#2b2b2b", MUTED, 1)
    for index, number in enumerate(rules.WHEEL):
        angle = -90 + index * 360 / 37
        half = 180 / 37
        selected = number == landed
        bg = colors[rules.roulette_color(number)]
        c.draw.pieslice((x - r, y - r, x + r, y + r), angle - half, angle + half, fill=bg, outline=INK)
        rad = radians(angle)
        c.text((x + 192 * cos(rad), y + 192 * sin(rad)), number, 17, ACCENT if selected else LIGHT, anchor="mm")
        if selected:
            c.ellipse((x + 163 * cos(rad) - 5, y + 163 * sin(rad) - 5,
                       x + 163 * cos(rad) + 5, y + 163 * sin(rad) + 5), ACCENT)
    if landed is not None:
        mid = -90 + rules.WHEEL.index(landed) * 360 / 37
        half = 180 / 37
        c.draw.arc((x - r, y - r, x + r, y + r), mid - half, mid + half, fill=ACCENT, width=8)
    c.ellipse((x - 151, y - 151, x + 151, y + 151), "#363636", "#696969", 3)
    c.ellipse((x - 120, y - 120, x + 120, y + 120), INK, MUTED, 2)
    number = landed if landed is not None else ("—" if final else "67")
    c.title((x, y - 23), number, 104, ACCENT, anchor="mm")
    label = {"red": "КРАСНОЕ", "black": "ЧЁРНОЕ", "green": "ЗЕЛЁНОЕ"}
    sector = label[rules.roulette_color(landed)] if landed is not None else ("ВОЗВРАТ" if final else "РОЗЫГРЫШ")
    c.text((x, y + 60), sector, 25, MUTED, anchor="mm")
    for index, (px, py, color) in enumerate(((119, 537, LIGHT), (156, 562, ACCENT), (110, 579, DANGER))):
        c.ellipse((px - 34, py - 27, px + 34, py + 30), "#111111")
        c.ellipse((px - 34, py - 32, px + 34, py + 22), color, INK, 4)
        c.ellipse((px - 24, py - 23, px + 24, py + 13), outline=INK, width=2)
        c.title((px, py - 5), (10, 25, 50)[index], 20, INK, anchor="mm")
    if final:
        _result(c, d)
        choice = _choice(d) if s.state else ""
        text = "  /  ".join(filter(None, (choice, f"Ставка  {money(s.stake)}")))
        c.text((599, 591), text, 28, MUTED, width=431, fit=True)
    else:
        c.title((574, 207), "КОЛЕСО", 96)
        c.title((575, 327), "ВРАЩАЕТСЯ", 77, ACCENT)
        c.text((582, 471), _choice(d), 32, width=445)
        c.text((582, 534), f"Ставка  {money(s.stake)}", 29, MUTED, width=445)


def _card(c, x, y, card):
    if card is None:
        c.rect((x, y, x + 94, y + 128), "#393939", ACCENT, 2)
        c.rect((x + 8, y + 8, x + 86, y + 120), outline=ACCENT, width=1)
        c.title((x + 47, y + 61), "67", 43, ACCENT, anchor="mm")
        return
    suit, rank = card[-1], card[:-1]
    color = "#414141" if suit in "HD" else INK
    c.rect((x, y, x + 94, y + 128), LIGHT, "#cccccc", 2)
    c.title((x + 10, y + 12), rank, 32, color)
    a, b = x + 52, y + 79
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
    c.header("БЛЭКДЖЕК  /  ЗАКРЫТЫЙ СТОЛ")
    c.rect((48, 112, 557, 615), "#2d2d2d", LINE, 2)
    for i, (label, hand) in enumerate((("ДИЛЕР", dealer), ("ИГРОК", player))):
        y = 136 + i * 230
        visible = hand if final or i == 1 else hand[:1]
        total = rules.hand_total(visible)[0] if visible else "—"
        if not final and i == 0:
            total = f"{total} + ?"
        c.text((72, y), label, 29, MUTED)
        c.text((532, y), total, 35, ACCENT, anchor="rt")
        cards = hand if final or i == 1 else [hand[0], None]
        step = min(110, 360 // max(1, len(cards) - 1))
        for index, card in enumerate(cards):
            _card(c, 71 + index * step, y + 55, card)
        if i == 0:
            c.line((70, y + 205, 533, y + 205))
    if final:
        _result(c, d)
        c.text((599, 590), f"Ставка  {money(s.stake)}", 28, MUTED)
    else:
        c.title((591, 190), "ВАШ ХОД", 92)
        c.text((597, 330), f"Ставка  {money(s.stake)}", 35, ACCENT, width=430)
        c.text((597, 418), "Взять карту или остановиться", 27, MUTED, width=433)
        c.text((597, 483), "Дилер стоит на любых 17", 27, MUTED)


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

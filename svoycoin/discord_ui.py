import re

import discord

from . import rules
from .economy import BACKGROUNDS, FRAMES

COMPONENT = re.compile(r"sc:([0-9a-f]{32}):([0-9]{1,14}):([a-z0-9_]{1,28})")


def custom_id(session, action):
    return f"sc:{session.id}:{session.version}:{action}"


class Control(discord.ui.DynamicItem[discord.ui.Button | discord.ui.Select | discord.ui.UserSelect], template=COMPONENT):
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction):
        values = ()
        if isinstance(self.item, discord.ui.Select):
            values = self.item.values
        if isinstance(self.item, discord.ui.UserSelect) and len(self.item.values) == 1:
            recipient = self.item.values[0]
            if isinstance(recipient, discord.Member) and recipient.guild.id == interaction.guild_id:
                values = (recipient.id, recipient.bot)
        await interaction.client.handle_control(interaction, self.custom_id, values)


def build_view(s, service, *, account=None):
    view = discord.ui.View(timeout=None)
    primary = discord.ButtonStyle.primary
    secondary = discord.ButtonStyle.secondary
    success = discord.ButtonStyle.success
    danger = discord.ButtonStyle.danger

    def button(action, label, style=secondary, *, row=None, disabled=False):
        view.add_item(Control(discord.ui.Button(
            custom_id=custom_id(s, action), label=label, style=style, row=row, disabled=disabled,
        )))

    def select(action, placeholder, labels, chosen, row):
        options = [discord.SelectOption(label=label, value=key, default=key == chosen)
                   for key, label in labels.items()]
        view.add_item(Control(discord.ui.Select(
            custom_id=custom_id(s, action), placeholder=placeholder, options=options, row=row,
        )))

    if s.kind == "hub":
        for i, (action, label) in enumerate((
            ("nav_balance", "Баланс"), ("nav_daily", "Ежедневка"), ("nav_top", "Топ"),
            ("nav_profile", "Профиль"), ("nav_marriage", "Брак"), ("nav_casino", "Казино"),
        )):
            button(action, label, primary if action == "nav_casino" else secondary, row=i // 3)
    elif s.kind == "casino":
        for key, name in rules.GAMES.items():
            button(f"game_{key}", name, primary, row=0)
        if s.state.get("has_last"):
            button("last", "Последняя партия", row=1)
        button("nav_hub", "В хаб", row=1)
    elif s.kind == "settings":
        style = account["style"]
        select("frame", "Рамка", FRAMES, style["frame"], 0)
        select("background", "Фон", BACKGROUNDS, style["background"], 1)
        button("back", "К профилю", row=2)
    elif s.kind in {"balance", "daily", "profile", "top"}:
        if s.kind == "profile" and s.state["subject"] == s.owner_id:
            button("settings", "Оформление", primary)
        button("nav_hub", "В хаб")
    elif s.kind == "marriage":
        if account["spouse"]:
            button("divorce", "Развод", danger, row=1)
        else:
            view.add_item(Control(discord.ui.UserSelect(custom_id=custom_id(s, "propose"),
                                                         placeholder="Кому сделать предложение", row=0)))
        button("nav_hub", "В хаб", row=1)
    elif s.kind == "proposal":
        button("accept", "Принять", success, disabled=s.status == "finished")
        button("decline", "Отклонить", danger, disabled=s.status == "finished")
    elif s.kind == "divorce" and "other" in s.state:
        button("divorce_yes", "Подтвердить развод", danger, disabled=s.status == "finished")
        button("divorce_no", "Отмена", disabled=s.status == "finished")
    elif s.status == "draft":
        if s.kind in {"coin", "roulette"}:
            labels = rules.SIDES if s.kind == "coin" else rules.ROULETTE_BETS
            select("choose", "Выберите сторону" if s.kind == "coin" else "Вид ставки",
                   labels, s.state.get("choice"), 0)
        button("stake", "Ввести ставку" if s.stake is None else "Изменить ставку", primary, row=1)
        button("confirm", "Подтвердить и списать", success, row=1, disabled=not service.draft_ready(s))
        button("nav_casino", "К играм", row=1)
    elif s.kind == "coin":
        button("flip", "Бросить", primary, disabled=s.status == "finished")
    elif s.kind == "roulette":
        button("settle", "Выпало" if s.status == "finished" else "Розыгрыш", disabled=True)
    elif s.kind == "mines":
        finished = s.status == "finished"
        opened = s.state.get("opened", [])
        for i in range(16):
            label = rules.coordinate(i)
            if i in opened:
                label += " ◇"
            elif finished and i in s.state.get("mines", []):
                label += " ×"
            button(f"cell{i}", label, success if i in opened else secondary, row=i // 4,
                   disabled=finished or i in opened)
        button("cash", "Забрать", success, row=4, disabled=finished or not opened)
    elif s.kind == "blackjack":
        button("hit", "Взять", primary, disabled=s.status == "finished")
        button("stand", "Стоп", disabled=s.status == "finished")
    return view if view.children else None


class BetModal(discord.ui.Modal):
    def __init__(self, session, config):
        super().__init__(title="Ставка · СВОЙcoin", custom_id=custom_id(session, "submit"), timeout=300)
        self.add_item(discord.ui.Label(
            text=f"Ставка ({config.min_bet}–{config.max_bet})",
            component=discord.ui.TextInput(custom_id="amount", max_length=13,
                                           default=str(session.stake) if session.stake else None),
        ))
        if session.kind == "roulette" and session.state.get("choice") == "number":
            number = session.state.get("number")
            self.add_item(discord.ui.Label(
                text="Номер сектора (0–36)",
                component=discord.ui.TextInput(custom_id="number", max_length=2,
                                               default=str(number) if number is not None else None),
            ))


def modal_values(data):
    fields = {}

    def visit(node):
        if node.get("custom_id") in {"amount", "number"}:
            fields[node["custom_id"]] = node.get("value", "")
        if "component" in node:
            visit(node["component"])
        for child in node.get("components", ()):
            visit(child)

    visit(data)
    return tuple(fields[name] for name in ("amount", "number") if name in fields)

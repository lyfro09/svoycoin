"""Discord server directory and typed edits for the administration panel."""
import asyncio
from dataclasses import dataclass

import discord
from discord.http import Route

from .panel_settings import SNOWFLAKE

PAGE_SIZE = 50
CHANNEL_TYPES = {0, 2, 4, 5, 13, 15, 16}
THREAD_TYPES = {10, 11, 12}
TEXT_TYPES = {0, 5, 15, 16}
SLOWMODE_TYPES = {0, 2, 13, 15, 16} | THREAD_TYPES


class DirectoryError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def json_fields(value, allowed):
    if not isinstance(value, dict) or not value or set(value) - allowed:
        raise DirectoryError("Проверь поля формы.")
    return dict(value)


def text_field(value, limit, label, *, allow_empty=False):
    if not isinstance(value, str) or len(value) > limit or not (allow_empty or value.strip()):
        raise DirectoryError(f"{label} должно содержать {'до' if allow_empty else 'от 1 до'} {limit} символов.")
    return value.strip()


def snowflake(value):
    if not isinstance(value, str) or not SNOWFLAKE.fullmatch(value):
        raise DirectoryError("Некорректный ID Discord.")
    return value


def role_rank(role):
    return int(role["position"]), -int(role["id"])


def roles_for(member, roles, guild):
    ids = set(member.get("roles", ())) | {guild}
    return [role for role in roles if role["id"] in ids]


def has_permission(roles, permission):
    combined = 0
    for role in roles:
        combined |= int(role["permissions"])
    return bool(combined & (discord.Permissions.administrator.flag | permission))


@dataclass
class Directory:
    http: object
    bot_id: str
    guild_id: str
    actor_id: str
    guild: dict
    roles: list
    actor: dict
    bot_member: dict | None = None

    @classmethod
    async def open(cls, http, bot_id, guild_id, actor_id, *, edit=False):
        guild_id, actor_id = snowflake(guild_id), snowflake(actor_id)
        guild, roles, actor = await asyncio.gather(
            http.get_guild(int(guild_id)), http.get_roles(int(guild_id)),
            http.get_member(int(guild_id), int(actor_id)),
        )
        directory = cls(http, bot_id, guild_id, actor_id, guild, roles, actor)
        if not directory.owner and not has_permission(directory.actor_roles, discord.Permissions.administrator.flag):
            raise DirectoryError("Для каталога нужны права администратора Discord.", 403)
        if edit:
            directory.bot_member = await http.get_member(int(guild_id), int(bot_id))
        return directory

    @property
    def owner(self):
        return self.guild["owner_id"] == self.actor_id

    @property
    def actor_roles(self):
        return roles_for(self.actor, self.roles, self.guild_id)

    @property
    def bot_roles(self):
        return roles_for(self.bot_member or {}, self.roles, self.guild_id)

    def manages_rank(self, rank):
        actor_rank = max(map(role_rank, self.actor_roles), default=(0, 0))
        bot_rank = max(map(role_rank, self.bot_roles), default=(0, 0))
        return (self.owner or rank < actor_rank) and rank < bot_rank

    def role_editable(self, role):
        return (role["id"] != self.guild_id and not role.get("managed") and self.manages_rank(role_rank(role))
                and has_permission(self.bot_roles, discord.Permissions.manage_roles.flag))

    def member_editable(self, member):
        member_id = member["user"]["id"]
        rank = max(map(role_rank, roles_for(member, self.roles, self.guild_id)), default=(0, 0))
        return member_id not in {self.guild["owner_id"], self.bot_id} and self.manages_rank(rank)

    @property
    def reason(self):
        return f"Панель СВОИ · Discord {self.actor_id}"

    def role_item(self, role):
        return {key: role[key] for key in ("id", "name", "color", "hoist", "mentionable", "managed", "position")} | {
            "editable": self.role_editable(role), "everyone": role["id"] == self.guild_id,
        }

    def channel_item(self, item):
        return {key: item.get(key) for key in ("id", "name", "type", "parent_id", "topic", "position",
                                               "rate_limit_per_user", "user_limit")} | {
            "editable": item["type"] in CHANNEL_TYPES | THREAD_TYPES and has_permission(
                self.bot_roles, discord.Permissions.manage_threads.flag if item["type"] in THREAD_TYPES
                else discord.Permissions.manage_channels.flag),
        }

    def member_item(self, member):
        user = member["user"]
        allowed = self.member_editable(member)
        return {
            "id": user["id"], "name": member.get("nick") or user.get("global_name") or user["username"],
            "username": user["username"], "nick": member.get("nick"), "bot": user.get("bot", False),
            "avatar": user.get("avatar"), "roles": member["roles"],
            "can_nick": allowed and has_permission(self.bot_roles, discord.Permissions.manage_nicknames.flag),
            "can_roles": allowed and has_permission(self.bot_roles, discord.Permissions.manage_roles.flag),
        }

    async def channels(self):
        return await self.http.get_all_guild_channels(int(self.guild_id))

    async def list(self, section, query, after):
        if section == "roles":
            roles = sorted(self.roles, key=role_rank, reverse=True)
            selected = [self.role_item(role) for role in roles if matches(role, query)]
            return {"items": selected, "can_create": has_permission(self.bot_roles, discord.Permissions.manage_roles.flag)}
        if section == "channels":
            guild = int(self.guild_id)
            channels = list(await self.channels())
            try:
                active = await self.http.request(Route("GET", "/guilds/{guild_id}/threads/active", guild_id=guild))
            except discord.Forbidden:
                active = {}
            channels += active.get("threads", [])
            parent_names = {item["id"]: item["name"] for item in channels}
            selected = [self.channel_item(item) | {"parent_name": parent_names.get(item.get("parent_id"))}
                        for item in channels if matches(item, query)]
            selected.sort(key=lambda item: (item["type"] != 4, item["parent_name"] or "", item["position"] or 0, item["name"]))
            return {"items": selected, "categories": categories(channels),
                    "can_create": has_permission(self.bot_roles, discord.Permissions.manage_channels.flag)}
        if section != "members":
            raise DirectoryError("Раздел не найден.", 404)
        guild = int(self.guild_id)
        cursor = None
        if query and SNOWFLAKE.fullmatch(query):
            try:
                members = [await self.http.get_member(guild, int(query))]
            except discord.NotFound:
                members = []
        elif query:
            members = await self.http.request(Route("GET", "/guilds/{guild_id}/members/search", guild_id=guild),
                                              params={"query": query, "limit": 1000})
        else:
            try:
                members = await self.http.get_members(guild, PAGE_SIZE + 1, int(after) if after else None)
            except discord.Forbidden as error:
                raise DirectoryError("Поиск по имени и ID доступен. Для полного списка включи Server Members Intent у бота панели.",
                                     424) from error
            members.sort(key=lambda member: int(member["user"]["id"]))
            if len(members) > PAGE_SIZE:
                members = members[:PAGE_SIZE]
                cursor = members[-1]["user"]["id"]
        return {"items": [self.member_item(item) for item in members], "next": cursor,
                "roles": [self.role_item(role) for role in sorted(self.roles, key=role_rank, reverse=True)]}

    async def update(self, section, target, payload):
        if section == "roles":
            return await self.update_role(target, payload)
        if section == "channels":
            return await self.update_channel(target, payload)
        if section == "members" and target != "new":
            return await self.update_member(target, payload)
        raise DirectoryError("Действие недоступно.", 404)

    async def update_role(self, target, payload):
        fields = json_fields(payload, {"name", "color", "hoist", "mentionable"})
        if "name" in fields:
            fields["name"] = text_field(fields["name"], 100, "Имя роли")
        if "color" in fields and (type(fields["color"]) is not int or not 0 <= fields["color"] <= 0xFFFFFF):
            raise DirectoryError("Проверь цвет роли.")
        if any(key in fields and type(fields[key]) is not bool for key in ("hoist", "mentionable")):
            raise DirectoryError("Проверь настройки отображения роли.")
        guild = int(self.guild_id)
        if target == "new":
            if not has_permission(self.bot_roles, discord.Permissions.manage_roles.flag):
                raise DirectoryError("Боту нужно право «Управлять ролями».", 403)
            if "name" not in fields:
                raise DirectoryError("Укажи название роли.")
            return await self.http.create_role(guild, reason=self.reason, permissions="0", **fields)
        role_id = snowflake(target)
        role = next((role for role in self.roles if role["id"] == role_id), None)
        if not role:
            raise DirectoryError("Роль не найдена.", 404)
        if not self.role_editable(role):
            raise DirectoryError("Эту роль защищает иерархия Discord.", 403)
        return await self.http.edit_role(guild, int(target), reason=self.reason, **fields)

    async def update_channel(self, target, payload):
        fields = json_fields(payload, {"name", "topic", "parent_id", "rate_limit_per_user", "user_limit", "type"})
        new = target == "new"
        guild = int(self.guild_id)
        if new:
            channel_type = fields.pop("type", 0)
            if type(channel_type) is not int or channel_type not in {0, 2, 4} or "name" not in fields:
                raise DirectoryError("Выбери текстовый, голосовой канал или категорию и укажи имя.")
        else:
            if "type" in fields:
                raise DirectoryError("Тип существующего канала задаётся в Discord.")
            existing = await self.http.get_channel(int(snowflake(target)))
            if existing.get("guild_id") != self.guild_id:
                raise DirectoryError("Канал не найден на этом сервере.", 404)
            channel_type = existing["type"]
        permission = (discord.Permissions.manage_threads.flag if channel_type in THREAD_TYPES
                      else discord.Permissions.manage_channels.flag)
        if not has_permission(self.bot_roles, permission):
            raise DirectoryError("Боту не хватает прав на управление каналом.", 403)
        if "name" in fields:
            fields["name"] = text_field(fields["name"], 100, "Название канала")
        if "topic" in fields:
            if channel_type not in TEXT_TYPES:
                raise DirectoryError("Тема доступна для текстовых каналов и форумов.")
            fields["topic"] = text_field(fields["topic"], 4096 if channel_type in {15, 16} else 1024, "Тема", allow_empty=True)
        if "rate_limit_per_user" in fields:
            value = fields["rate_limit_per_user"]
            if channel_type not in SLOWMODE_TYPES or type(value) is not int or not 0 <= value <= 21600:
                raise DirectoryError("Медленный режим задаётся в секундах от 0 до 21600.")
        if "user_limit" in fields:
            value = fields["user_limit"]
            maximum = 10000 if channel_type == 13 else 99
            if channel_type not in {2, 13} or type(value) is not int or not 0 <= value <= maximum:
                raise DirectoryError(f"Допустимый лимит участников от 0 до {maximum}.")
        if "parent_id" in fields:
            parent = fields["parent_id"]
            if channel_type in THREAD_TYPES | {4}:
                raise DirectoryError("Категория для этого канала не меняется.")
            if parent is not None and not any(item["id"] == snowflake(parent) for item in categories(await self.channels())):
                raise DirectoryError("Выбери категорию этого сервера.")
        if new:
            return await self.http.create_channel(guild, channel_type, reason=self.reason, **fields)
        return await self.http.edit_channel(int(target), reason=self.reason, **fields)

    async def update_member(self, target, payload):
        guild, member_id = int(self.guild_id), int(snowflake(target))
        fields = json_fields(payload, {"nick", "role", "assigned"})
        member = await self.http.get_member(guild, member_id)
        if not self.member_editable(member):
            raise DirectoryError("Этого участника защищает иерархия Discord.", 403)
        if set(fields) == {"nick"}:
            if not has_permission(self.bot_roles, discord.Permissions.manage_nicknames.flag):
                raise DirectoryError("Боту нужно право «Управлять никнеймами».", 403)
            nick = fields["nick"]
            if nick is not None:
                nick = text_field(nick, 32, "Никнейм", allow_empty=True) or None
            return await self.http.edit_member(guild, member_id, nick=nick, reason=self.reason)
        if set(fields) == {"role", "assigned"} and type(fields["assigned"]) is bool:
            role_id = snowflake(fields["role"])
            role = next((role for role in self.roles if role["id"] == role_id), None)
            if not role or not self.role_editable(role):
                raise DirectoryError("Эту роль нельзя назначить или снять через панель.", 403)
            method = self.http.add_role if fields["assigned"] else self.http.remove_role
            return await method(guild, member_id, int(role_id), reason=self.reason)
        raise DirectoryError("Сохраняй никнейм и каждую роль отдельным действием.")


def matches(item, query):
    folded = query.casefold()
    return folded in item["name"].casefold() or folded == item["id"]


def categories(channels):
    return [{"id": item["id"], "name": item["name"]} for item in channels if item["type"] == 4]

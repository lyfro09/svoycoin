"""In-memory Discord directory used by the local dashboard preview."""
from copy import deepcopy


class DirectoryPreview:
    def __init__(self):
        self.data = {}
        self.sequence = 300

    def get(self, guild):
        guild = str(guild)
        if guild not in self.data:
            self.data[guild] = {
                "roles": [
                    {"id": guild, "name": "@everyone", "color": 0, "position": 0, "permissions": "0"},
                    {"id": "900", "name": "СВОИ Автоматизация", "color": 0x6BF6AD,
                     "position": 9, "permissions": "8", "managed": True},
                    {"id": "101", "name": "Участник", "color": 0x94CBA1, "position": 1, "permissions": "0"},
                    {"id": "102", "name": "СВОИ", "color": 0x6BF6AD, "position": 2, "permissions": "0", "hoist": True},
                    {"id": "103", "name": "Команда", "color": 0xB49FE3, "position": 3, "permissions": "0"},
                ],
                "channels": [
                    {"id": "210", "name": "Общение", "type": 4, "position": 0},
                    {"id": "211", "name": "общий", "type": 0, "parent_id": "210", "topic": "Общение участников", "position": 1},
                    {"id": "212", "name": "новости", "type": 5, "parent_id": "210", "position": 2},
                    {"id": "213", "name": "Войс", "type": 4, "position": 3},
                    {"id": "201", "name": "Создать комнату", "type": 2, "parent_id": "213", "position": 4},
                    {"id": "202", "name": "Гостиная", "type": 2, "parent_id": "213", "position": 5},
                ],
                "members": [
                    {"user": {"id": "127001", "username": "lyfro"}, "nick": None, "roles": ["103"]},
                    {"user": {"id": "127002", "username": "miata"}, "nick": "Мята", "roles": ["101", "102"]},
                    {"user": {"id": "127003", "username": "sever"}, "nick": "Север", "roles": ["101"]},
                    {"user": {"id": "127004", "username": "koi"}, "nick": "Кои", "roles": ["101"]},
                    {"user": {"id": "127999", "username": "svoi", "bot": True}, "nick": None, "roles": ["900"]},
                ],
            }
        return self.data[guild]

    async def get_guild(self, guild):
        return {"id": str(guild), "owner_id": "127001"}

    async def get_roles(self, guild):
        return [dict(hoist=False, mentionable=False, managed=False) | item for item in self.get(guild)["roles"]]

    async def get_member(self, guild, member):
        return deepcopy(next(item for item in self.get(guild)["members"] if item["user"]["id"] == str(member)))

    async def get_members(self, guild, limit, after):
        return [deepcopy(item) for item in self.get(guild)["members"]
                if int(item["user"]["id"]) > (after or 0)][:limit]

    async def get_all_guild_channels(self, guild):
        return [item | {"guild_id": str(guild)} for item in self.get(guild)["channels"]]

    async def get_channel(self, channel):
        for guild, data in self.data.items():
            for item in data["channels"]:
                if item["id"] == str(channel):
                    return item | {"guild_id": guild}

    async def request(self, route, **kwargs):
        if route.path.endswith("/threads/active"):
            return {"threads": []}
        query = kwargs["params"]["query"].casefold()
        guild = route.url.split("/guilds/")[1].split("/")[0]
        return [deepcopy(member) for member in self.get(guild)["members"]
                if any(value.casefold().startswith(query)
                       for value in (member["user"]["username"], member.get("nick") or ""))]

    async def create_role(self, guild, reason, **fields):
        self.sequence += 1
        self.get(guild)["roles"].append({"id": str(self.sequence), "position": 1, "color": 0} | fields)

    async def edit_role(self, guild, role, reason, **fields):
        next(item for item in self.get(guild)["roles"] if item["id"] == str(role)).update(fields)

    async def create_channel(self, guild, channel_type, reason, **fields):
        self.sequence += 1
        self.get(guild)["channels"].append({"id": str(self.sequence), "type": channel_type, "position": 99} | fields)

    async def edit_channel(self, channel, reason, **fields):
        item = await self.get_channel(channel)
        next(row for row in self.get(item["guild_id"])["channels"] if row["id"] == str(channel)).update(fields)

    async def edit_member(self, guild, member, reason, **fields):
        next(item for item in self.get(guild)["members"] if item["user"]["id"] == str(member)).update(fields)

    async def add_role(self, guild, member, role, reason):
        current = await self.get_member(guild, member)
        await self.edit_member(guild, member, reason, roles=sorted(set(current["roles"]) | {str(role)}))

    async def remove_role(self, guild, member, role, reason):
        current = await self.get_member(guild, member)
        await self.edit_member(guild, member, reason, roles=sorted(set(current["roles"]) - {str(role)}))

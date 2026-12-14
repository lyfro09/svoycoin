from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from svoycoin.directory import Directory, DirectoryError
from svoycoin.directory_preview import DirectoryPreview


class DirectoryRulesTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = DirectoryPreview()
        self.directory = await Directory.open(self.http, "127999", "200", "127001", edit=True)

    async def test_roles_member_actions_and_managed_protection(self):
        rows = (await self.directory.list("roles", "", ""))["items"]
        self.assertIn("@everyone", [item["name"] for item in rows])
        self.assertTrue(next(item for item in rows if item["id"] == "101")["editable"])
        self.assertFalse(next(item for item in rows if item["id"] == "900")["editable"])
        await self.directory.update("roles", "101", {"name": "Участники", "color": 0x66FFAA})
        await self.directory.update("members", "127003", {"role": "102", "assigned": True})
        await self.directory.update("members", "127003", {"nick": "Тихий север"})
        member = await self.http.get_member(200, 127003)
        self.assertEqual(member["nick"], "Тихий север")
        self.assertIn("102", member["roles"])
        for section, target, request in (
            ("members", "127003", {"role": "900", "assigned": True}),
            ("members", "127001", {"nick": "Владелец"}),
            ("roles", "900", {"name": "Управляемая роль"}),
            ("roles", "101", {"permissions": "8"}),
        ):
            with self.assertRaises(DirectoryError):
                await self.directory.update(section, target, request)

    async def test_channel_category_and_cross_guild_guard(self):
        await self.directory.update("channels", "211", {"parent_id": "213", "topic": "Тест"})
        self.assertEqual((await self.http.get_channel(211))["topic"], "Тест")
        await self.directory.update("channels", "202", {"name": "А", "user_limit": 50})
        self.assertEqual((await self.http.get_channel(202))["user_limit"], 50)
        with self.assertRaises(DirectoryError):
            await self.directory.update("channels", "211", {"user_limit": 50})
        with self.assertRaises(DirectoryError):
            await self.directory.update("channels", "211", {"parent_id": "212"})
        other = await Directory.open(self.http, "127999", "201", "127001", edit=True)
        with self.assertRaises(DirectoryError) as error:
            await other.update("channels", "211", {"topic": "Не трогать"})
        self.assertEqual(error.exception.status, 404)

    async def test_member_cursor_and_administrator_check(self):
        self.http.get_members = AsyncMock(return_value=[
            {"user": {"id": str(i), "username": f"user-{i}"}, "roles": []} for i in range(1000, 1051)
        ])
        result = await self.directory.list("members", "", "")
        self.assertEqual(len(result["items"]), 50)
        self.assertEqual(result["next"], "1049")
        await self.directory.list("members", "", "1049")
        self.http.get_members.assert_awaited_with(200, 51, 1049)
        with self.assertRaises(DirectoryError) as error:
            await Directory.open(self.http, "127999", "200", "127004", edit=True)
        self.assertEqual(error.exception.status, 403)

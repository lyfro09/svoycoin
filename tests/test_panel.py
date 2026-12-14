import asyncio
from time import time
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer

from svoycoin.directory_preview import DirectoryPreview
from svoycoin.panel import Panel, PanelConfig
from tests.helpers import Fixture


class DashboardHTTPTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().set_debug(False)
        self.fixture = Fixture()
        self.addCleanup(self.fixture.close)
        bot = SimpleNamespace(service=self.fixture.service, config=self.fixture.config,
                              get_guild=lambda guild: guild == 100, is_ready=lambda: True)
        self.origin = "https://panel.example"
        self.key = "integration-test-key" * 2
        self.panel = Panel(bot, PanelConfig(self.origin, agent_key=self.key))
        self.panel.discord = AsyncMock(return_value=[
            {"id": "100", "name": "First", "owner": False, "permissions": "32"},
            {"id": "200", "name": "Second", "owner": True, "permissions": "0"},
            {"id": "300", "name": "Third", "owner": False, "permissions": "0"},
        ])
        self.panel.sessions["test-user"] = {"user": {"id": "10", "username": "test"},
                                            "token": "test", "until": time() + 60}
        self.client = TestClient(TestServer(self.panel.app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.auth = {"Cookie": "svoi_dashboard=test-user", "Origin": self.origin}

    async def test_saved_settings_reach_the_economy_and_follow_current_discord_permissions(self):
        self.assertEqual((await self.client.get("/api/servers")).status, 401)
        reply = await self.client.get("/api/servers", headers=self.auth)
        self.assertEqual([server["id"] for server in (await reply.json())["servers"]], ["100"])
        path = "/api/settings/100/economy"
        data = {"revision": 0, "patch": {"start_balance": 350, "daily_reward": 35}}
        self.assertEqual((await self.client.put(path, headers=self.auth | {"Origin": "https://other.example"},
                                                json=data)).status, 403)
        self.assertEqual((await self.client.put(path, headers=self.auth, json=data)).status, 200)
        self.assertEqual((await self.client.put(path, headers=self.auth, json=data)).status, 409)
        self.assertEqual(self.fixture.service.account(100, 8)["balance"], 350)
        self.assertEqual(self.fixture.open("daily", guild=100, user=8).state["reward"], 35)
        self.assertEqual(self.fixture.service.account(200, 8)["balance"], 1000)
        self.assertEqual(self.panel.pending()["revision"], 1)
        self.panel.discord.return_value[0]["permissions"] = "0"
        self.assertEqual((await self.client.get(path, headers=self.auth)).status, 404)

    async def test_agent_reports_connected_servers_and_receives_valid_selection(self):
        agent = "/agent/applications"
        inventory = [{"id": "200", "revision": 0, "roles": [{"id": "500", "name": "Member"}],
                      "channels": [], "defaults": {"approve": False, "interval": 2000, "join_role": "",
                                                  "tag_role": "", "voice_lobby": "",
                                                  "voice_banner": False, "publish_logs": False}}]
        self.assertEqual((await self.client.post(agent, json=inventory)).status, 401)
        agent_auth = {"Authorization": f"Bearer {self.key}"}
        reply = await self.client.post(agent, json=inventory, headers=agent_auth)
        self.assertEqual((await reply.json())["200"]["revision"], 0)
        path = "/api/settings/200/applications"
        for role, status in (("501", 400), ("500", 200)):
            reply = await self.client.put(path, headers=self.auth, json={
                "revision": 0, "patch": {"join_role": role, "approve": True},
            })
            self.assertEqual(reply.status, status)
        reply = await self.client.post(agent, json=inventory, headers=agent_auth)
        self.assertEqual((await reply.json())["200"],
                         {"revision": 1, "overrides": {"join_role": "500", "approve": True}})
        inventory[0]["revision"] = 1
        await self.client.post(agent, json=inventory, headers=agent_auth)
        reply = await self.client.get(path, headers=self.auth)
        self.assertEqual((await reply.json())["applied"], 1)

    async def test_manage_server_access_does_not_grant_directory_or_cross_guild_access(self):
        target = "/api/directory/100/roles"
        self.assertEqual((await self.client.get(target, headers=self.auth)).status, 403)
        self.assertEqual((await self.client.get("/api/directory/300/roles", headers=self.auth)).status, 404)
        self.panel.discord.return_value[0].update(owner=True, permissions="8")
        self.panel.sessions["test-user"]["user"]["id"] = "127001"
        self.panel.bot.http = DirectoryPreview()
        self.panel.bot.user = SimpleNamespace(id=127999)
        response = await self.client.get(target, headers=self.auth)
        self.assertEqual(response.status, 200)
        self.assertTrue((await response.json())["can_create"])
        response = await self.client.put(target + "/101", headers=self.auth, json={"name": "Друзья"})
        self.assertEqual(response.status, 200)
        response = await self.client.get(target + "?q=друзья", headers=self.auth)
        self.assertEqual([role["id"] for role in (await response.json())["items"]], ["101"])


    async def test_private_discord_link_exchanges_once_and_permissions_are_rechecked(self):
        guild = SimpleNamespace(id=100)
        self.panel.bot.guilds = [guild]
        self.panel.bot.http = SimpleNamespace(
            get_guild=AsyncMock(return_value={"name": "First", "owner_id": "10"}),
            get_member=AsyncMock(return_value={"user": {"id": "10"}, "roles": []}),
            get_roles=AsyncMock(return_value=[]),
        )
        user = SimpleNamespace(id=10, name="owner", global_name=None, avatar=None)
        link = self.panel.private_login(user)
        code = link.split("#login=")[1]
        exchange = await self.client.post("/auth/code", headers={"Origin": self.origin}, json={"code": code})
        self.assertEqual(exchange.status, 200)
        self.assertTrue(exchange.cookies["svoi_dashboard"]["httponly"])
        self.assertTrue(exchange.cookies["svoi_dashboard"]["secure"])
        replay = await self.client.post("/auth/code", headers={"Origin": self.origin}, json={"code": code})
        self.assertEqual(replay.status, 401)
        browser = {"Cookie": "svoi_dashboard=" + exchange.cookies["svoi_dashboard"].value}
        response = await self.client.get("/api/servers", headers=browser)
        self.assertEqual([server["id"] for server in (await response.json())["servers"]], ["100"])
        self.panel.bot.http.get_guild.return_value["owner_id"] = "20"
        response = await self.client.get("/api/servers", headers=browser)
        self.assertEqual((await response.json())["servers"], [])

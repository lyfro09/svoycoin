"""The SVOI dashboard runs on the economy bot's HTTP port."""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
from dataclasses import dataclass
from os import environ
from pathlib import Path
from time import time
from urllib.parse import urlencode, urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout, web
import discord
from discord import Permissions
from discord.http import HTTPClient

from .directory import Directory, DirectoryError, has_permission, roles_for, snowflake

from .panel_settings import APPLICATION_FIELDS, ECONOMY_FIELDS, SNOWFLAKE, PanelSettings, SettingsConflict

LOG = logging.getLogger(__name__)
DISCORD = "https://discord.com/api/v10"
ASSETS = Path(__file__).with_name("web")
SESSION = "svoi_dashboard"


@dataclass(frozen=True)
class PanelConfig:
    origin: str
    client_id: str = ""
    client_secret: str = ""
    agent_key: str = ""
    github_repo: str = ""
    github_token: str = ""
    host: str = "0.0.0.0"
    port: int = 3000
    demo: bool = False
    directory_token: str = ""

    @classmethod
    def from_env(cls):
        if not (origin := environ.get("PANEL_PUBLIC_URL", "").strip().rstrip("/")):
            return None
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username:
            raise ValueError("PANEL_PUBLIC_URL должен быть HTTPS-адресом панели без пути.")
        client_id = environ.get("PANEL_DISCORD_CLIENT_ID", "")
        client_secret = environ.get("PANEL_DISCORD_CLIENT_SECRET", "")
        if (client_id or client_secret) and (not SNOWFLAKE.fullmatch(client_id) or not client_secret):
            raise ValueError("Для панели нужны PANEL_DISCORD_CLIENT_ID и PANEL_DISCORD_CLIENT_SECRET.")
        key = environ.get("PANEL_AGENT_KEY", "")
        if key and (len(key) < 32 or not key.isascii()):
            raise ValueError("PANEL_AGENT_KEY должен содержать минимум 32 символа ASCII.")
        return cls(origin, client_id, client_secret, key,
                   environ.get("PANEL_GITHUB_REPO", ""), environ.get("PANEL_GITHUB_TOKEN", ""),
                   port=int(environ.get("PORT", "3000")),
                   directory_token=environ.get("PANEL_DIRECTORY_BOT_TOKEN", ""))


class Panel:
    def __init__(self, bot, config):
        self.bot = bot
        self.config = config
        self.store = PanelSettings(bot.service.storage, bot.config)
        self.economy_defaults = {k: getattr(bot.config, k) for k in ECONOMY_FIELDS}
        self.directory_http = None
        self.directory_bot = None
        self.directory_login = asyncio.Lock()
        self.directory_retry = 0
        self.sessions = {}
        self.states = {}
        self.login_codes = {}
        self.applications = {}
        self.agent_seen = 0
        self.app = web.Application(client_max_size=512 * 1024, middlewares=[self.security])
        self.app.add_routes([
            web.get("/", self.index),
            web.get("/login", self.login),
            web.get("/api/login", self.login_method),
            web.post("/auth/code", self.exchange_code),
            web.get("/auth/discord", self.callback),
            web.post("/logout", self.logout),
            web.get("/api/servers", self.servers),
            web.get("/api/directory/{guild}/{section}", self.directory_list),
            web.put("/api/directory/{guild}/{section}/{target}", self.directory_update),
            web.get("/api/settings/{guild}/{bot}", self.settings),
            web.put("/api/settings/{guild}/{bot}", self.save),
            web.post("/agent/applications", self.agent),
            web.get("/health", self.health),
        ])
        for name in ("app.js", "directory.js", "style.css", "economy.png", "applications.png", "hero.webp"):
            self.app.router.add_get("/" + name, self.asset)

    @web.middleware
    async def security(self, request, handler):
        try:
            if request.method in {"POST", "PUT"} and not request.path.startswith("/agent/"):
                if request.headers.get("Origin") != self.config.origin:
                    raise web.HTTPForbidden(text="Откройте настройки через сайт СВОИ.")
            response = await handler(request)
        except DirectoryError as error:
            response = web.Response(text=str(error), status=error.status)
        except web.HTTPException as error:
            response = error
        except (ClientError, TimeoutError):
            response = web.HTTPServiceUnavailable(text="Внешний сервис временно недоступен.")
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' https://cdn.discordapp.com; "
                                       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        })
        if isinstance(response, web.HTTPException):
            raise response
        return response

    async def index(self, request):
        return web.FileResponse(ASSETS / "index.html")

    async def asset(self, request):
        return web.FileResponse(ASSETS / request.path[1:])

    async def health(self, request):
        return web.json_response({"ready": self.bot.is_ready(), "applications": time() - self.agent_seen < 40})

    async def start(self):
        self.http = ClientSession(timeout=ClientTimeout(total=9))
        self.runner = web.AppRunner(self.app, access_log=None)
        try:
            await self.runner.setup()
            await web.TCPSite(self.runner, self.config.host, self.config.port).start()
        except BaseException:
            await self.close()
            raise
        self.archive_task = asyncio.create_task(self.archive_loop()) if (
            self.config.github_repo and self.config.github_token
        ) else None
        LOG.info("Панель СВОИ запущена на порту %d", self.config.port)

    async def close(self):
        if task := getattr(self, "archive_task", None):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self.runner.cleanup()
        if self.directory_http is not None:
            await self.directory_http.close()
        await self.http.close()

    def cookie(self, response, name, value, age):
        response.set_cookie(name, value, secure=not self.config.demo,
                            httponly=True, samesite="Lax", max_age=age, path="/")

    async def login_method(self, request):
        return web.json_response({"oauth": bool(self.config.client_id)})

    def private_login(self, user):
        now = time()
        self.login_codes = {code: entry for code, entry in self.login_codes.items()
                            if entry[1] > now and entry[0]["id"] != str(user.id)}
        if len(self.login_codes) >= 500:
            return None
        token = secrets.token_urlsafe(32)
        user_data = {"id": str(user.id), "username": user.name,
                     "global_name": user.global_name, "avatar": user.avatar.key if user.avatar else None}
        self.login_codes[token] = (user_data, now + 180)
        return f"{self.config.origin}/#login={token}"

    def new_session(self, request, response, user, age, token=None):
        self.sessions.pop(request.cookies.get(SESSION), None)
        self.sessions = {key: value for key, value in self.sessions.items() if value["until"] > time()}
        if len(self.sessions) >= 500:
            raise web.HTTPTooManyRequests()
        session_id = secrets.token_urlsafe(32)
        self.sessions[session_id] = {"user": user, "token": token, "until": time() + age}
        self.cookie(response, SESSION, session_id, age)
        return response

    async def exchange_code(self, request):
        try:
            values = await request.json()
            code = values.get("code") if isinstance(values, dict) else None
        except ValueError:
            code = None
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
            raise web.HTTPUnauthorized(text="Открой личную ссылку из команды /панель заново.")
        entry = self.login_codes.pop(code, None)
        if not entry or entry[1] <= time():
            raise web.HTTPUnauthorized(text="Ссылка истекла или уже использована. Введи /панель заново.")
        return self.new_session(request, web.json_response({}), entry[0], 8 * 3600)

    async def login(self, request):
        if self.config.demo or not self.config.client_id:
            raise web.HTTPFound("/")
        self.states = {value: until for value, until in self.states.items() if until > time()}
        if len(self.states) >= 500:
            raise web.HTTPTooManyRequests()
        state = secrets.token_urlsafe(32)
        self.states[state] = time() + 300
        query = urlencode({
            "client_id": self.config.client_id, "redirect_uri": self.config.origin + "/auth/discord",
            "response_type": "code", "scope": "identify guilds", "state": state,
        })
        response = web.HTTPFound("https://discord.com/oauth2/authorize?" + query)
        self.cookie(response, "svoi_state", state, 300)
        return response

    async def callback(self, request):
        if not self.config.client_id:
            raise web.HTTPNotFound()
        state = request.query.get("state", "")
        if not state or state != request.cookies.get("svoi_state") or self.states.pop(state, 0) <= time():
            raise web.HTTPBadRequest(text="Срок входа истёк. Вернитесь на главную и войдите снова.")
        if request.query.get("error"):
            raise web.HTTPFound("/")
        async with self.http.post(DISCORD + "/oauth2/token", data={
            "grant_type": "authorization_code", "code": request.query.get("code", ""),
            "client_id": self.config.client_id, "client_secret": self.config.client_secret,
            "redirect_uri": self.config.origin + "/auth/discord",
        }, allow_redirects=False) as response:
            if response.status != 200:
                raise web.HTTPBadRequest(text="Discord не подтвердил вход. Попробуйте ещё раз.")
            token = await response.json()
        user = await self.discord(token["access_token"], "/users/@me")
        response = web.HTTPFound("/")
        response.del_cookie("svoi_state")
        return self.new_session(request, response, user, min(8 * 3600, int(token["expires_in"])),
                                token["access_token"])

    async def logout(self, request):
        self.sessions.pop(request.cookies.get(SESSION), None)
        response = web.json_response({})
        response.del_cookie(SESSION)
        return response

    async def discord(self, token, path):
        async with self.http.get(DISCORD + path, headers={"Authorization": f"Bearer {token}"},
                                 allow_redirects=False) as response:
            if response.status == 401:
                raise web.HTTPUnauthorized(text="Войдите через Discord повторно.")
            if response.status != 200:
                raise web.HTTPServiceUnavailable(text="Discord временно не отвечает.")
            return await response.json()

    async def discord_grants(self, user_id, guild_id=None):
        if guild_id:
            candidates = {int(guild_id)}
        else:
            candidates = {guild.id for guild in self.bot.guilds} | {int(guild) for guild in self.applications}
        alt = await self.secondary_directory_bot() if self.config.directory_token else None
        limit = asyncio.Semaphore(5)

        async def lookup(target):
            cached = self.bot.get_guild(target)
            http = self.bot.http if cached is not None else alt[0] if alt and str(target) in self.applications else None
            if http is None:
                return None
            async with limit:
                try:
                    record, member, roles = await asyncio.gather(
                        http.get_guild(target, with_counts=False), http.get_member(target, int(user_id)),
                        http.get_roles(target))
                    owner_id, name, icon = record["owner_id"], record["name"], record.get("icon")
                except (discord.NotFound, discord.Forbidden):
                    return None
            role_set = roles_for(member, roles, str(target))
            owner = owner_id == user_id
            admin = has_permission(role_set, Permissions.administrator.flag)
            manager = has_permission(role_set, Permissions.manage_guild.flag)
            if owner or manager:
                permissions = (Permissions.administrator.flag if admin else 0) | (Permissions.manage_guild.flag if manager else 0)
                return str(target), {"owner": owner, "name": name, "icon": icon, "permissions": permissions}
            return None

        async with asyncio.timeout(18):
            grants = await asyncio.gather(*(lookup(target) for target in candidates))
        return dict(entry for entry in grants if entry is not None)

    async def access(self, request):
        if self.config.demo:
            return {"id": "127001", "username": "lyfro", "global_name": "lyfro"}, {
                "1575296477960474684": {"name": "СВОИ", "icon": None, "owner": True},
                "1456738240192804363": {"name": "Тестовый сервер", "icon": None, "owner": True},
            }
        session = self.sessions.get(request.cookies.get(SESSION))
        if not session or session["until"] <= time():
            raise web.HTTPUnauthorized(text="Войдите через Discord.")
        if session["token"] is None:
            allowed = await self.discord_grants(session["user"]["id"], request.match_info.get("guild"))
            return session["user"], allowed
        entries = await self.discord(session["token"], "/users/@me/guilds?limit=200")
        allowed = {entry["id"]: entry for entry in entries if entry["owner"] or (
            int(entry["permissions"]) & (Permissions.administrator.flag | Permissions.manage_guild.flag))}
        return session["user"], allowed

    def bots(self, guild):
        bots = {}
        if self.bot.get_guild(int(guild)):
            bots["economy"] = {"online": self.bot.is_ready()}
        if entry := self.applications.get(guild):
            bots["applications"] = {"online": time() - self.agent_seen < 40, "revision": entry["revision"]}
        return bots

    @staticmethod
    def can_manage_directory(guild):
        return bool(guild.get("owner") or int(guild.get("permissions") or 0) & Permissions.administrator.flag)

    async def secondary_directory_bot(self):
        if not self.config.directory_token:
            return None
        async with self.directory_login:
            if time() < self.directory_retry:
                return None
            if self.directory_http is None:
                http = HTTPClient(asyncio.get_running_loop(), max_ratelimit_timeout=30)
                try:
                    async with asyncio.timeout(9):
                        user = await http.static_login(self.config.directory_token)
                except (discord.DiscordException, ClientError, TimeoutError):
                    await http.close()
                    self.directory_retry = time() + 30
                    return None
                self.directory_http = http
                self.directory_bot = user["id"]
        return self.directory_http, self.directory_bot

    async def directory_contexts(self, request):
        user, allowed = await self.access(request)
        guild = snowflake(request.match_info["guild"])
        if guild not in allowed or not self.bots(guild):
            raise DirectoryError("Сервер недоступен.", 404)
        if not self.can_manage_directory(allowed[guild]):
            raise DirectoryError("Для каталога нужны права администратора Discord.", 403)
        if self.config.demo:
            yield await Directory.open(self.bot.http, str(self.bot.user.id), guild, user["id"], edit=True)
            return
        own = ((self.bot.http, str(self.bot.user.id))
               if self.bot.get_guild(int(guild)) and self.bot.user else None)
        secondary = await self.secondary_directory_bot()
        for candidate in (secondary, own):
            if candidate is None:
                continue
            try:
                yield await Directory.open(*candidate, guild, user["id"], edit=True)
            except (discord.Forbidden, discord.NotFound):
                continue

    async def directory_list(self, request):
        section = request.match_info["section"]
        query = request.query.get("q", "").strip()
        after = request.query.get("after", "")
        if len(query) > 100:
            raise DirectoryError("Поиск ограничен 100 символами.")
        if after:
            snowflake(after)
        error = None
        async with asyncio.timeout(22):
            async for directory in self.directory_contexts(request):
                try:
                    return web.json_response(await directory.list(section, query, after))
                except DirectoryError as failure:
                    if failure.status != 424:
                        raise
                    error = failure
                except discord.Forbidden:
                    error = DirectoryError("Discord не дал боту доступ к списку.", 403)
        raise error or DirectoryError("Подключённый бот не смог открыть каталог Discord.", 503)

    async def directory_update(self, request):
        try:
            values = await request.json()
        except (ValueError, TypeError) as error:
            raise DirectoryError("Проверь поля формы.") from error
        section, target = request.match_info["section"], request.match_info["target"]
        async with asyncio.timeout(22):
            async for directory in self.directory_contexts(request):
                try:
                    await directory.update(section, target, values)
                except discord.NotFound as error:
                    raise DirectoryError("Объект больше не доступен в Discord.", 404) from error
                except discord.Forbidden as error:
                    raise DirectoryError("Discord отклонил изменение. Проверь права бота и порядок ролей.", 403) from error
                except discord.HTTPException as error:
                    status = 400 if error.status == 400 else 503
                    raise DirectoryError("Discord не применил изменение. Проверь значения и попробуй снова.", status) from error
                return web.json_response({"saved": True})
        raise DirectoryError("Подключённый бот не смог открыть каталог Discord.", 503)

    async def servers(self, request):
        user, allowed = await self.access(request)
        return web.json_response({"user": {k: user.get(k) for k in ("id", "username", "global_name", "avatar")},
                                  "servers": [{"id": guild, "name": item["name"],
                                               "icon": item.get("icon"), "bots": bots,
                                               "directory": self.can_manage_directory(item)}
                                              for guild, item in allowed.items() if (bots := self.bots(guild))],
                                  "archive": bool(self.config.github_repo and self.config.github_token),
                                  "demo": self.config.demo})

    async def target(self, request):
        user, allowed = await self.access(request)
        guild, bot = request.match_info["guild"], request.match_info["bot"]
        if guild not in allowed or bot not in self.bots(guild):
            raise web.HTTPNotFound(text="Бот или сервер недоступен.")
        if bot == "economy":
            return user, guild, bot, {"defaults": self.economy_defaults, "roles": [], "channels": []}
        return user, guild, bot, self.applications[guild]

    async def settings(self, request):
        _, guild, bot, inventory = await self.target(request)
        result = await asyncio.to_thread(self.store.get, guild, bot, inventory["defaults"])
        return web.json_response(result | {
            "roles": inventory["roles"], "channels": inventory["channels"],
            "applied": result["revision"] if bot == "economy" else inventory["revision"],
            "online": self.bots(guild).get(bot, {}).get("online", False),
        })

    async def save(self, request):
        user, guild, bot, inventory = await self.target(request)
        if bot == "applications" and time() - self.agent_seen >= 40:
            raise web.HTTPServiceUnavailable(text="Антикраш не на связи. Попробуйте после подключения.")
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("Проверьте значения полей.")
            revision = await asyncio.to_thread(
                self.store.save, guild, bot, data.get("revision"), data.get("patch"), user["id"], inventory)
        except SettingsConflict as error:
            raise web.HTTPConflict(text=str(error)) from error
        except (ValueError, TypeError) as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        if self.config.demo and bot == "applications":
            inventory["revision"] = revision
        return web.json_response({"revision": revision})

    async def agent(self, request):
        key = self.config.agent_key
        expected = f"Bearer {key}".encode()
        actual = request.headers.get("Authorization", "").encode()
        if not key or not hmac.compare_digest(actual, expected):
            raise web.HTTPUnauthorized()
        try:
            data = await request.json()
            if not isinstance(data, list) or len(data) > 250:
                raise ValueError
            inventory = {}
            for entry in data:
                guild = entry["id"]
                if not SNOWFLAKE.fullmatch(guild):
                    raise ValueError
                defaults = entry["defaults"]
                if set(defaults) != set(APPLICATION_FIELDS):
                    raise ValueError
                current = {"defaults": defaults, "revision": max(0, int(entry["revision"]))}
                for key in ("roles", "channels"):
                    current[key] = [{"id": e["id"], "name": e["name"][:100]}
                                    for e in entry[key] if SNOWFLAKE.fullmatch(e["id"])]
                for name, value in defaults.items():
                    PanelSettings.validate("applications", name, value if name not in (
                        "voice_lobby", "tag_role", "join_role") else "", current)
                inventory[guild] = current
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise web.HTTPBadRequest() from error
        self.applications = inventory
        self.agent_seen = time()
        return web.json_response(await asyncio.to_thread(self.agent_settings, list(inventory)))

    def agent_settings(self, guilds):
        with self.store.storage.connect() as db:
            return {guild: dict(zip(("revision", "overrides"), self.store.read(db, guild, "applications")))
                    for guild in guilds}

    def pending(self):
        with self.store.storage.connect() as db:
            row = db.execute("SELECT * FROM panel_changes WHERE archived IS NULL ORDER BY id LIMIT 1").fetchone()
            return dict(row) if row else None

    def mark_archived(self, change):
        with self.store.storage.transaction() as db:
            db.execute("UPDATE panel_changes SET archived=? WHERE id=?", (int(time()), change["id"]))

    async def archive_loop(self):
        while True:
            try:
                if not (change := await asyncio.to_thread(self.pending)):
                    await asyncio.sleep(5)
                    continue
                await self.archive(change)
                await asyncio.to_thread(self.mark_archived, change)
            except Exception:
                LOG.warning("GitHub не принял резервную копию настроек. Повтор через минуту.", exc_info=True)
                await asyncio.sleep(60)

    async def archive(self, change):
        repo = self.config.github_repo
        if not re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", repo):
            raise ValueError("Некорректный PANEL_GITHUB_REPO")
        url = f"https://api.github.com/repos/{repo}"
        headers = {"Authorization": f"Bearer {self.config.github_token}",
                   "Accept": "application/vnd.github+json"}
        async with self.http.get(url, headers=headers, allow_redirects=False) as response:
            metadata = await response.json()
            if response.status != 200 or not metadata.get("private"):
                raise RuntimeError("Для снимков настроек нужен приватный репозиторий GitHub.")
        guild, bot, revision = (change[k] for k in ("guild_id", "bot", "revision"))
        entry = {"guild": guild, "bot": bot, "revision": revision, "created": change["created"],
                 "overrides": json.loads(change["overrides"])}
        raw = (json.dumps(entry, ensure_ascii=False, indent=2) + "\n").encode()
        digest = hashlib.sha256(raw).hexdigest()[:16]
        endpoint = f"{url}/contents/servers/{guild}/{bot}/{revision}-{digest}.json"
        async with self.http.get(endpoint, headers=headers, allow_redirects=False) as response:
            if response.status == 200:
                if base64.b64decode((await response.json())["content"]) == raw:
                    return
                raise RuntimeError("В архиве уже есть другая версия этих настроек.")
            if response.status != 404:
                raise RuntimeError(f"GitHub HTTP {response.status}")
        async with self.http.put(endpoint, headers=headers, allow_redirects=False, json={
            "message": f"Save {bot} settings, revision {revision}",
            "content": base64.b64encode(raw).decode(),
        }) as response:
            if response.status not in (200, 201):
                raise RuntimeError(f"GitHub HTTP {response.status}")

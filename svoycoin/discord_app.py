import asyncio
import logging
from io import BytesIO

import aiohttp
import discord
from discord import app_commands

from .panel import Panel, PanelConfig
from .discord_ui import COMPONENT, BetModal, Control, build_view, modal_values
from .economy import UserError
from .giveaway_ui import GiveawayController, Join, register_giveaways
from .render import Person, RenderData, render, roulette_gif
from .service import Service

LOG = logging.getLogger(__name__)


class ClubBot(discord.Client):
    def __init__(self, config, *, service=None):
        super().__init__(intents=discord.Intents(guilds=True), allowed_mentions=discord.AllowedMentions.none())
        self.config = config
        self.service = service if service is not None else Service(config)
        self.tree = app_commands.CommandTree(self)
        self.message_locks = tuple(asyncio.Lock() for _ in range(64))
        self.giveaways = GiveawayController(self)
        self.giveaway_task = None
        self.sweeper = None
        self.panel = None

    async def setup_hook(self):
        await asyncio.to_thread(self.service.storage.migrate)
        try:
            if panel_config := PanelConfig.from_env():
                self.panel = Panel(self, panel_config)
                await self.panel.start()
        except Exception:
            self.panel = None
            LOG.exception("Панель СВОИ не запущена. Проверьте конфигурацию.")
        if self.panel and self.tree.get_command("панель") is None:
            self.tree.add_command(app_commands.Command(
                name="панель", description="Получить личную ссылку на панель СВОИ",
                callback=self.panel_login))
        backlog = await asyncio.to_thread(self.service.expire)
        self.add_dynamic_items(Control, Join)
        if self.config.guild_id:
            guild = discord.Object(self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()
        LOG.info("СВОИ: команды /розыгрыш и /рерол синхронизированы")
        self.giveaway_task = asyncio.create_task(self.giveaways.run(), name="svoycoin-giveaways")
        self.sweeper = asyncio.create_task(self.expiry_loop(backlog), name="svoycoin-expiry")

    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def panel_login(self, interaction: discord.Interaction):
        if not self.panel or not interaction.guild_id or not (
            interaction.permissions.manage_guild or interaction.permissions.administrator
        ):
            await self.private(interaction, "Для входа в панель нужны права управления сервером.")
            return
        link = self.panel.private_login(interaction.user)
        if not link:
            await self.private(interaction, "Слишком много запросов. Попробуйте через несколько минут.")
            return
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Открыть панель СВОИ", url=link))
        await interaction.response.send_message(
            "Личная ссылка действует три минуты и открывается один раз.", view=view, ephemeral=True)

    async def close(self):
        jobs = [job for job in (self.sweeper, self.giveaway_task) if job]
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
        if self.panel:
            await self.panel.close()
            self.panel = None
        await super().close()

    def lock_for(self, message):
        return self.message_locks[message % len(self.message_locks)]

    @staticmethod
    async def private(interaction, text):
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            LOG.warning("Не удалось отправить приватный ответ.")

    async def slash(self, interaction, kind, member=None):
        if interaction.guild_id is None or interaction.channel_id is None:
            await self.private(interaction, "Эта команда доступна на сервере.")
            return
        if kind == "proposal" and (member is None or member.bot or member.id == interaction.user.id):
            await self.private(interaction, "Выберите другого участника сервера. Боты не могут вступать в брак.")
            return
        try:
            deferred = await interaction.response.defer(thinking=True)
            message_id = deferred.message_id if deferred else None
            if message_id is None:
                message_id = (await interaction.original_response()).id
            session = await asyncio.to_thread(
                self.service.open, kind, interaction.guild_id, interaction.user.id, interaction.channel_id,
                message_id, str(interaction.id), other=member.id if member else None,
                is_bot=member.bot if member else False,
            )
        except UserError as error:
            await self.fail_slash(interaction, str(error))
            return
        except discord.HTTPException:
            LOG.warning("Не удалось создать сообщение для команды %s", kind, exc_info=True)
            return
        people = {interaction.user.id: interaction.user}
        if member:
            people[member.id] = member
        async with self.lock_for(session.message_id):
            shown = await self.present(interaction, session, people, initial=True)
        if shown and shown.status == "spinning":
            await self.finish_spin(interaction, shown, people)

    async def fail_slash(self, interaction, text):
        try:
            # Complete a public defer before using a private follow-up.
            await interaction.edit_original_response(content="Карточка недоступна.")
        except discord.HTTPException:
            LOG.debug("Не удалось закрыть отложенный ответ.", exc_info=True)
            return
        await self.private(interaction, text)
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            LOG.debug("Не удалось удалить отложенный ответ.", exc_info=True)

    async def handle_control(self, interaction, raw_id, values=(), *, modal=False):
        match = COMPONENT.fullmatch(raw_id)
        if match is None or modal != (match[3] == "submit"):
            await self.private(interaction, "Эта кнопка недоступна.")
            return
        if interaction.guild_id is None or interaction.channel_id is None or interaction.message is None:
            await self.private(interaction, "Исходное сообщение недоступно.")
            return
        session_id, version, move = match[1], int(match[2]), match[3]
        context = (interaction.guild_id, interaction.user.id, interaction.channel_id, interaction.message.id)
        try:
            if move == "stake":
                session = await asyncio.to_thread(self.service.check, session_id, version, move, *context)
                config = await asyncio.to_thread(self.service.guild_config, session.guild_id)
                await interaction.response.send_modal(BetModal(session, config))
                return
            await interaction.response.defer(thinking=False)
            people = {interaction.user.id: interaction.user}
            async with self.lock_for(interaction.message.id):
                session = await asyncio.to_thread(
                    self.service.apply, session_id, version, "stake" if modal else move, *context,
                    str(interaction.id), values,
                )
                shown = await self.present(interaction, session, people)
            if shown and shown.status == "spinning":
                await self.finish_spin(interaction, shown, people)
        except UserError as error:
            await self.private(interaction, str(error))
        except discord.HTTPException:
            LOG.warning("Discord не принял подтверждение действия %s", move, exc_info=True)
        except Exception:
            LOG.exception("Ошибка обработки действия %s", move)
            await self.private(interaction, "Экран временно недоступен. Проверьте /казино или откройте команду снова.")

    async def on_interaction(self, interaction):
        # The gateway event also arrives after a restart, when Discord.py has no in-memory Modal.
        if interaction.type is discord.InteractionType.modal_submit:
            data = interaction.data or {}
            raw_id = data.get("custom_id", "")
            if raw_id.startswith("sc:"):
                await self.handle_control(interaction, raw_id, modal_values(data), modal=True)

    async def finish_spin(self, interaction, session, people):
        delay = max(0, session.expires_at - self.service.clock())
        if delay:
            await asyncio.sleep(delay)
        async with self.lock_for(session.message_id):
            current = await asyncio.to_thread(self.service.settle_spin, session.id)
            if current and current.status == "finished" and current.message_id == session.message_id:
                await self.present(interaction, current, people)

    async def present(self, interaction, session, people, *, initial=False):
        latest = await asyncio.to_thread(self.service.get, session.id)
        if latest is None or latest.message_id != session.message_id:
            text = "Карточка устарела. Откройте /казино, чтобы найти текущую партию."
            if initial:
                await self.fail_slash(interaction, text)
            else:
                await self.private(interaction, text)
            return None
        session = latest
        try:
            config = await asyncio.to_thread(self.service.guild_config, session.guild_id)
            payload = await self.payload(session, people, config=config)
            await interaction.edit_original_response(**payload)
            if session.status == "spinning":
                duration = session.state.get("animation_seconds", config.spin_seconds)
                return await asyncio.to_thread(self.service.spin_displayed, session, duration)
            return session
        except discord.HTTPException:
            LOG.warning("Discord не принял обновление сессии %s версии %d", session.id, session.version,
                        exc_info=True)
            text = ("Экран не обновился. Откройте /казино, чтобы восстановить партию или итог."
                    if session.kind in {"coin", "mines", "roulette", "blackjack", "casino"}
                    else "Экран не обновился. Откройте команду снова.")
            if initial:
                await self.fail_slash(interaction, text)
            else:
                await self.private(interaction, text)
            return None

    async def payload(self, session, people, *, config=None):
        if config is None:
            config = await asyncio.to_thread(self.service.guild_config, session.guild_id)
        owner_account = await asyncio.to_thread(self.service.account, session.guild_id, session.owner_id)
        subject_id = session.state.get("subject", session.owner_id)
        account = owner_account
        if subject_id != session.owner_id:
            account = await asyncio.to_thread(self.service.account, session.guild_id, subject_id)
        spouse = account["spouse"] if session.kind in {"profile", "settings", "marriage"} else None
        other_id = session.state.get("other") or (spouse["user_id"] if spouse else None)
        leaders = await asyncio.to_thread(self.service.economy.leaderboard, session.guild_id) if session.kind == "top" else []
        ids = {session.owner_id, subject_id, *(row["user_id"] for row in leaders)}
        if other_id:
            ids.add(other_id)
        ids = sorted(ids)
        resolved = await asyncio.gather(*(self.person(session.guild_id, user, people) for user in ids))
        persons = dict(zip(ids, resolved))
        data = RenderData(session, persons[session.owner_id], owner_account["balance"], config,
                          self.service.now(), persons[subject_id], persons.get(other_id), account,
                          [(persons[row["user_id"]], row["balance"]) for row in leaders])
        duration = session.state.get("animation_seconds", config.spin_seconds)
        if session.status == "spinning" and duration:
            content = await asyncio.to_thread(roulette_gif, data, duration)
            filename = "svoi-roulette.gif"
        else:
            content = await asyncio.to_thread(render, data)
            filename = "svoi.png"
        view = build_view(session, self.service, account=account)
        attachment = discord.File(BytesIO(content), filename=filename)
        return {"attachments": [attachment], "view": view}

    async def person(self, guild_id, user_id, people, *, with_avatar=True):
        guild = self.get_guild(guild_id)
        user = people.get(user_id) or (guild.get_member(user_id) if guild else None) or self.get_user(user_id)
        if user is None and guild:
            try:
                user = await asyncio.wait_for(guild.fetch_member(user_id), timeout=2.5)
            except (discord.HTTPException, aiohttp.ClientError, TimeoutError):
                pass
        if user is None:
            return Person(f"Участник {user_id}")
        if not with_avatar:
            return Person(user.display_name)
        try:
            asset = user.display_avatar.replace(size=256, static_format="png")
            avatar = await asyncio.wait_for(asset.read(), timeout=2.5)
        except (discord.HTTPException, aiohttp.ClientError, TimeoutError, OSError):
            avatar = None
        return Person(user.display_name, avatar)

    async def expiry_loop(self, backlog):
        await self.wait_until_ready()
        await asyncio.gather(*(self.publish_expired(session) for session in backlog))
        while not self.is_closed():
            try:
                expired = await asyncio.to_thread(self.service.expire)
                await asyncio.gather(*(self.publish_expired(session) for session in expired))
            except Exception:
                LOG.exception("Ошибка при завершении просроченных сессий.")
            await asyncio.sleep(self.config.sweep_interval)

    async def publish_expired(self, session):
        try:
            async with self.lock_for(session.message_id):
                latest = await asyncio.to_thread(self.service.get, session.id)
                if latest is None or (latest.version, latest.message_id) != (session.version, session.message_id):
                    return
                message = self.get_partial_messageable(session.channel_id, guild_id=session.guild_id)
                payload = await self.payload(session, {})
                await message.get_partial_message(session.message_id).edit(**payload)
        except discord.NotFound:
            LOG.info("Сообщение сессии %s удалено.", session.id)
        except Exception:
            LOG.exception("Не удалось обновить просроченную сессию %s.", session.id)


def create_bot(config, *, service=None):
    bot = ClubBot(config, service=service)
    tree = bot.tree
    register_giveaways(bot)

    @tree.command(name="экономика", description="Открыть экономику СВОИ")
    @app_commands.guild_only()
    async def economy(interaction: discord.Interaction):
        await bot.slash(interaction, "hub")

    @tree.command(name="баланс", description="Показать свой баланс")
    @app_commands.guild_only()
    async def balance(interaction: discord.Interaction):
        await bot.slash(interaction, "balance")

    @tree.command(name="ежедневка", description="Получить ежедневную награду")
    @app_commands.guild_only()
    async def daily(interaction: discord.Interaction):
        await bot.slash(interaction, "daily")

    @tree.command(name="топ", description="Открыть рейтинг по балансу на сервере")
    @app_commands.guild_only()
    async def top(interaction: discord.Interaction):
        await bot.slash(interaction, "top")

    @tree.command(name="профиль", description="Показать профиль и статистику")
    @app_commands.guild_only()
    @app_commands.rename(member="участник")
    @app_commands.describe(member="Оставьте пустым, чтобы открыть свой профиль")
    async def profile(interaction: discord.Interaction, member: discord.Member | None = None):
        await bot.slash(interaction, "profile", member)

    @tree.command(name="казино", description="Открыть игры или восстановить текущую партию")
    @app_commands.guild_only()
    async def casino(interaction: discord.Interaction):
        await bot.slash(interaction, "casino")

    marriage = app_commands.Group(name="брак", description="Предложение и развод", guild_only=True)

    @marriage.command(name="предложить", description="Сделать предложение участнику сервера")
    @app_commands.rename(member="участник")
    async def propose(interaction: discord.Interaction, member: discord.Member):
        await bot.slash(interaction, "proposal", member)

    @marriage.command(name="развод", description="Открыть подтверждение развода")
    async def divorce(interaction: discord.Interaction):
        await bot.slash(interaction, "divorce")

    tree.add_command(marriage)

    @tree.error
    async def on_tree_error(interaction, error):
        LOG.error("Ошибка slash-команды: %s", error, exc_info=error)
        await bot.private(interaction, "Команда временно недоступна. Попробуйте открыть её снова.")

    return bot

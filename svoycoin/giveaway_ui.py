import asyncio
import logging
import re
from contextlib import closing
from io import BytesIO

import discord
from discord import app_commands

from .economy import UserError
from .giveaways import Giveaways, parse_fields
from .render import Person, giveaway_card

LOG = logging.getLogger(__name__)


async def admin(interaction):
    if interaction.guild_id and interaction.permissions.administrator:
        return True
    await interaction.response.send_message("Команда доступна только администраторам сервера.", ephemeral=True)
    return False


class GiveawayModal(discord.ui.Modal, title="Новый розыгрыш · СВОИ"):
    def __init__(self):
        super().__init__(timeout=600)
        self.prize = discord.ui.TextInput(placeholder="Например, Discord Nitro на месяц", max_length=80)
        self.duration = discord.ui.TextInput(placeholder="1д, 1ч, 1м или 1д2ч30м", max_length=32)
        self.slots = discord.ui.TextInput(default="1", max_length=2)
        for label, field in (("Приз", self.prize), ("Длительность", self.duration),
                             ("Количество победителей (1–75)", self.slots)):
            self.add_item(discord.ui.Label(text=label, component=field))

    async def on_submit(self, interaction):
        if not await admin(interaction):
            return
        try:
            values = parse_fields(self.prize.value, self.duration.value, self.slots.value)
        except UserError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.client.giveaways.start(interaction, values)

    async def on_error(self, interaction, error):
        LOG.error("Не удалось создать розыгрыш", exc_info=error)
        await interaction.client.private(interaction, "Не удалось создать розыгрыш. Проверьте права бота в канале.")


class Join(discord.ui.DynamicItem[discord.ui.Button], template=r"svoi:join:(?P<message>[0-9]{1,20})"):
    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(item)

    async def callback(self, interaction):
        if (not interaction.guild_id or not interaction.message or
                self.custom_id != f"svoi:join:{interaction.message.id}"):
            await interaction.response.send_message("Карточка недоступна.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            joined = await asyncio.to_thread(
                interaction.client.giveaways.store.join, interaction.message.id, interaction.guild_id,
                interaction.channel_id, interaction.user.id, interaction.user.bot)
            text = "Вы участвуете в розыгрыше!" if joined else "Вы уже участвуете в этом розыгрыше."
        except UserError as error:
            text = str(error)
        except Exception:
            LOG.exception("Ошибка регистрации в розыгрыше")
            text = "Не удалось проверить участие. Попробуйте ещё раз."
        await interaction.edit_original_response(content=text)


def giveaway_view(item):
    view = discord.ui.View(timeout=None)
    finished = bool(item.round_no)
    view.add_item(Join(discord.ui.Button(
        custom_id=f"svoi:join:{item.message_id}", disabled=finished,
        label="Завершён" if finished else "Участвовать",
        style=discord.ButtonStyle.secondary if finished else discord.ButtonStyle.success)))
    return view


def giveaway_text(item):
    parts = [f"ID розыгрыша  `{item.message_id}`"]
    if not item.round_no:
        parts.append(f"Итоги <t:{item.ends}:R>")
    elif not item.winners:
        parts.append("Никто не принял участие.")
    else:
        title = "Победитель" if len(item.winners) == 1 else "Победители"
        parts.insert(0, f"{title}: " + ", ".join(f"<@{uid}>" for uid in item.winners))
    return "\n".join(parts)


class GiveawayController:
    def __init__(self, bot):
        self.bot = bot
        self.store = Giveaways(bot.service.storage, bot.service.now, bot.config)
        self.pending = {}
        self.limit = asyncio.Semaphore(4)
        self.lookup_limit = asyncio.Semaphore(5)

    async def winner(self, guild_id, user_id, with_avatar):
        async with self.lookup_limit:
            try:
                return await self.bot.person(guild_id, user_id, {}, with_avatar=with_avatar)
            except Exception:
                LOG.warning("Не удалось получить профиль победителя %s", user_id, exc_info=True)
                return Person(f"Участник {user_id}")

    async def start(self, interaction, values):
        if not interaction.app_permissions.attach_files:
            await interaction.edit_original_response(content="Дайте боту право прикреплять файлы в этом канале.")
            return
        # A normal channel message remains editable after the interaction token expires.
        message = await interaction.channel.send("Готовлю карточку розыгрыша…")
        async with self.bot.lock_for(message.id):
            try:
                item = await asyncio.to_thread(self.store.create, message.id, interaction.guild_id,
                                               interaction.channel_id, interaction.user.id, *values)
            except Exception:
                await message.delete()
                raise
            status = await self.publish(item)
        if status == "deleted":
            reply = "Сообщение розыгрыша удалено."
        else:
            reply = f"Розыгрыш создан. ID  `{message.id}`"
            if status == "retry":
                reply += "\nНе удалось показать карточку. Бот повторит попытку автоматически."
        await interaction.edit_original_response(content=reply)

    async def publish(self, item):
        status = "ok"
        rendered_at = None
        try:
            channel = self.bot.get_partial_messageable(item.channel_id, guild_id=item.guild_id)
            message = channel.get_partial_message(item.message_id)
            winners = await asyncio.gather(*(self.winner(item.guild_id, uid, len(item.winners) <= 3)
                                             for uid in item.winners))
            rendered_at = self.store.now()
            data = await asyncio.to_thread(giveaway_card, item, rendered_at, winners)
            with closing(discord.File(BytesIO(data), filename="svoi-giveaway.jpg")) as attachment:
                await message.edit(content=giveaway_text(item), attachments=[attachment],
                                   allowed_mentions=discord.AllowedMentions.none(), view=giveaway_view(item))
        except discord.NotFound:
            status = "deleted"
        except Exception:
            LOG.exception("Не удалось обновить розыгрыш %s", item.message_id)
            status = "retry"
        await asyncio.to_thread(self.store.published, item, rendered_at=rendered_at,
                                failed=status == "retry", deleted=status == "deleted")
        return status

    async def reroll(self, interaction, raw_id):
        if not await admin(interaction):
            return
        raw_id = raw_id.strip().strip("`")
        if not re.fullmatch(r"[0-9]{1,19}", raw_id) or not 0 < int(raw_id) < 2**63:
            await interaction.response.send_message("Скопируйте числовой ID из сообщения розыгрыша.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        message = int(raw_id)
        async with self.bot.lock_for(message):
            try:
                item = await asyncio.to_thread(self.store.reroll, interaction.guild_id, message, interaction.id)
            except UserError as error:
                await interaction.edit_original_response(content=str(error))
                return
            status = await self.publish(item)
        url = f"https://discord.com/channels/{item.guild_id}/{item.channel_id}/{message}"
        if status == "deleted":
            reply = "Исходное сообщение удалено. " + giveaway_text(item)
        elif status == "retry":
            reply = "Новые итоги сохранены. Бот повторит публикацию автоматически."
        else:
            reply = f"[Итоги обновлены]({url}). Новых победителей — {len(item.winners)}."
            if len(item.winners) < item.slots:
                reply += " Других участников, которые ещё не выигрывали, нет."
        await interaction.edit_original_response(content=reply)

    async def update(self, message):
        try:
            async with self.limit, self.bot.lock_for(message):
                item = await asyncio.to_thread(self.store.refresh, message)
                if item:
                    await self.publish(item)
        except Exception:
            LOG.exception("Ошибка обработки розыгрыша %s", message)
        finally:
            self.pending.pop(message, None)

    async def run(self):
        await self.bot.wait_until_ready()
        LOG.info("Розыгрыши готовы. Базовый интервал карточек %s с", self.bot.config.giveaway_refresh)
        try:
            while not self.bot.is_closed():
                try:
                    for message in await asyncio.to_thread(self.store.due):
                        if message not in self.pending:
                            self.pending[message] = asyncio.create_task(self.update(message))
                except Exception:
                    LOG.exception("Не удалось проверить сроки розыгрышей")
                # Check deadlines every second, independent of the card refresh interval.
                await asyncio.sleep(1 - self.bot.service.clock() % 1)
        finally:
            tasks = list(self.pending.values())
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def register_giveaways(bot):
    @bot.tree.command(name="розыгрыш", description="Создать розыгрыш в этом канале")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def giveaway(interaction: discord.Interaction):
        if await admin(interaction):
            await interaction.response.send_modal(GiveawayModal())

    @bot.tree.command(name="рерол", description="Выбрать новых победителей завершённого розыгрыша")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.rename(giveaway_id="id")
    @app_commands.describe(giveaway_id="ID из сообщения розыгрыша")
    async def reroll(interaction: discord.Interaction, giveaway_id: str):
        await bot.giveaways.reroll(interaction, giveaway_id)

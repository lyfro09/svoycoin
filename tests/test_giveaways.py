import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

import discord
from PIL import Image

from svoycoin.discord_app import create_bot
from svoycoin.economy import UserError
from svoycoin.giveaway_ui import giveaway_text
from svoycoin.giveaways import Giveaways, parse_fields
from svoycoin.render import Person, giveaway_card

from .helpers import Fixture, race
from .test_discord import FakeInteraction


class GiveawayTests(TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)
        self.store = Giveaways(self.f.service.storage, self.f.service.now)
        self.item = self.store.create(33, 1, 3, 5, "Приз", 60, 2)
        self.store.published(self.item)

    def test_format(self):
        for value, seconds in (("1д", 86400), ("1ч", 3600), ("1м", 60), ("1д2ч30м", 95400),
                               ("2Ч 15М", 8100), ("90м", 5400)):
            self.assertEqual(parse_fields("  Роль  ", value, "3"), ("Роль", seconds, 3))
        for bad in ("", "0м", "-1ч", "1.5ч", "1ч1ч", "3м2д", "3 ч 20", "9"*31+"д", "10"):
            with self.assertRaises(UserError):
                parse_fields("Приз", bad, "1")
        for bad in ("-1", "3.0", "76", "0", "1x"):
            with self.assertRaises(UserError):
                parse_fields("Приз", "1м", bad)
        with self.assertRaises(UserError):
            parse_fields("  ", "1м", "1")

    def test_deadline_and_duplicate_entries(self):
        def join():
            return self.store.join(33, 1, 3, 123, False)

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(job.result() for job in race(pool, join, join)), [False, True])
        for guild, channel, bot in ((2, 3, False), (1, 4, False), (1, 3, True)):
            with self.assertRaises(UserError):
                self.store.join(33, guild, channel, 33, bot)
        self.f.now = self.item.ends
        with self.assertRaises(UserError):
            join()
        ended = self.store.refresh(33)
        self.assertEqual((ended.entries, ended.winners), (1, (123,)))
        self.store.published(ended)
        self.assertFalse(self.store.due())
        self.assertIsNone(self.store.refresh(33))

    def test_five_second_cadence_retries_and_restart(self):
        self.f.now += 4
        self.assertEqual(self.store.due(), [])
        self.f.now += 1
        self.assertEqual(self.store.due(), [33])
        self.store.published(self.store.refresh(33))
        self.f.now = self.item.ends
        recovered = Giveaways(self.f.restart().storage, self.f.service.now)
        ended = recovered.refresh(33)
        self.assertEqual(ended.round_no, 1)
        self.assertFalse(ended.winners)
        self.assertIn("Никто", giveaway_text(ended))
        recovered.published(ended, failed=True)
        self.assertFalse(recovered.due())
        self.f.now += 10
        self.assertEqual(recovered.refresh(33).round_no, 1)
        recovered.published(ended, deleted=True)
        self.assertFalse(recovered.due())

    def test_reroll_is_unique_and_history_is_preserved(self):
        with self.assertRaises(UserError):
            self.store.reroll(1, 33, 120)
        for uid in range(1, 6):
            self.store.join(33, 1, 3, uid, False)
        self.f.now += 61
        first = self.store.refresh(33)
        self.assertEqual(len(set(first.winners)), 2)
        self.store.published(first)
        with self.assertRaises(UserError):
            self.store.reroll(2, 33, 121)
        second = self.store.reroll(1, 33, 122)
        self.assertEqual(len(second.winners), 2)
        self.assertTrue(set(first.winners).isdisjoint(second.winners))
        self.store.published(second)
        with self.assertRaises(UserError):
            self.store.reroll(1, 33, 122)
        third = self.store.reroll(1, 33, 123)
        self.assertEqual(set(first.winners+second.winners+third.winners), set(range(1, 6)))
        self.store.published(third)
        with self.assertRaises(UserError):
            self.store.reroll(1, 33, 124)
        self.assertIsNone(self.store.refresh(33))

    def test_slow_upload_skips_missed_ticks_and_respects_deadline(self):
        rendered_at = self.f.now
        self.f.now += 12
        self.store.published(self.item, rendered_at=rendered_at)
        self.assertEqual(self.store.due(), [33])
        current = self.store.refresh(33)
        self.store.published(current, rendered_at=self.f.now)
        self.assertFalse(self.store.due())
        self.f.now = current.ends
        self.store.published(current, rendered_at=current.ends-2)
        self.assertEqual(self.store.refresh(33).round_no, 1)

    def test_winner_names_and_mentions(self):
        for count in (1, 2, 3, 75):
            item = replace(self.item, winners=tuple(range(1, count+1)), round_no=1, slots=count, entries=count)
            people = [Person(f"Ник {i}") for i in item.winners]
            image = giveaway_card(item, item.ends, people)
            people[-1] = Person("Другой ник")
            self.assertNotEqual(image, giveaway_card(item, item.ends, people))
            title = "Победитель" if count == 1 else "Победители"
            self.assertEqual(giveaway_text(item).splitlines()[0],
                             title + ": " + ", ".join(f"<@{i}>" for i in item.winners))

    def test_long_prize_and_countdown(self):
        item = replace(self.item, prize="Ш"*80, slots=75, entries=154323)
        data = giveaway_card(item, self.f.now)
        self.assertNotEqual(data, giveaway_card(item, self.f.now+1))
        self.assertNotEqual(data, giveaway_card(replace(item, entries=1), self.f.now))
        with Image.open(BytesIO(data)) as im:
            self.assertEqual(im.size, (1280, 720))
        full = replace(item, round_no=1, winners=tuple(10**18+i for i in range(75)))
        self.assertLess(len(giveaway_text(full)), 2000)


class GiveawayDiscordTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)
        self.bot = create_bot(self.f.config, service=self.f.service)
        self.addAsyncCleanup(self.bot.close)
        self.message = SimpleNamespace(id=500, edit=AsyncMock(), delete=AsyncMock())
        self.channel = SimpleNamespace(send=AsyncMock(return_value=self.message),
                                       get_partial_message=Mock(return_value=self.message))
        self.bot.get_partial_messageable = Mock(return_value=self.channel)

    def admin(self):
        event = FakeInteraction(self.bot, 500, slash=True)
        event.permissions = discord.Permissions(administrator=True)
        event.app_permissions = discord.Permissions(attach_files=True)
        event.channel = self.channel
        return event

    async def test_admin_only_including_modal(self):
        event = self.admin()
        command = self.bot.tree.get_command("розыгрыш")
        self.assertTrue(command.default_permissions.administrator)
        await command.callback(event)
        modal = event.response.send_modal.await_args.args[0]
        for cmd, args in ((command.callback, ()), (modal.on_submit, ()),
                          (self.bot.tree.get_command("рерол").callback, ("500",))):
            denied = self.admin()
            denied.permissions = discord.Permissions.none()
            await cmd(denied, *args)
            self.assertTrue(denied.response.send_message.await_args.kwargs["ephemeral"])
        self.channel.send.assert_not_called()

    async def test_create_join_tick_finish_reroll_same_message(self):
        event = self.admin()
        await self.bot.tree.get_command("розыгрыш").callback(event)
        modal = event.response.send_modal.await_args.args[0]
        self.assertEqual(len(modal.to_dict()["components"]), 3)
        modal.prize._value = "Discord Nitro"
        modal.duration._value = "1м"
        modal.slots._value = "1"
        submit = self.admin()
        await modal.on_submit(submit)
        self.assertIn("500", submit.content_edits[0])
        sent = self.message.edit.await_args.kwargs
        self.assertIn("`500`", sent["content"])
        self.assertIsNone(sent["attachments"][0].description)
        # Reconstruct the join button using only the message and registered dynamic template.
        self.bot.tree.sync = AsyncMock()
        self.bot.wait_until_ready = AsyncMock(side_effect=asyncio.CancelledError)
        await self.bot.setup_hook()
        button = sent["view"].children[0]
        for user in (10, 11, 12):
            click = FakeInteraction(self.bot, 500, user=user, source_view=sent["view"])
            click.data = {"custom_id": button.custom_id, "component_type": 2}
            self.bot._connection._view_store.dispatch_view(2, button.custom_id, click)
            async with asyncio.timeout(2):
                while not click.content_edits:
                    await asyncio.sleep(.01)
            self.assertIn("участвуете", click.content_edits[0])
        self.f.now += 4
        await self.bot.giveaways.update(500)
        self.assertEqual(self.message.edit.await_count, 1)
        self.f.now += 1
        await self.bot.giveaways.update(500)
        self.assertEqual(self.message.edit.await_count, 2)
        self.f.now += 55
        self.bot.person = AsyncMock(return_value=Person("Мята"))
        self.message.edit.side_effect = OSError("upload failed")
        with self.assertLogs("svoycoin.giveaway_ui", "ERROR"):
            await self.bot.giveaways.update(500)
        result = self.message.edit.await_args.kwargs
        self.assertTrue(result["view"].children[0].item.disabled)
        self.assertRegex(result["content"], r"^Победитель: <@1[012]>\nID розыгрыша  `500`$")
        self.bot.person.assert_awaited_once()
        uid = self.bot.person.await_args.args[1]
        self.assertIn(f"<@{uid}>", result["content"])
        self.message.edit.side_effect = None
        self.f.now += 10
        await self.bot.giveaways.update(500)
        self.assertEqual(result["content"], self.message.edit.await_args.kwargs["content"])
        reroll = self.admin()
        await self.bot.tree.get_command("рерол").callback(reroll, "500")
        self.assertIn("Итоги обновлены", reroll.content_edits[0])
        updated = self.message.edit.await_args.kwargs["content"]
        self.assertTrue(updated.startswith("Победитель: <@"))
        self.assertNotEqual(updated, result["content"])
        self.channel.send.assert_awaited_once()
        self.assertTrue(all(call.args == (500,) for call in self.channel.get_partial_message.call_args_list))

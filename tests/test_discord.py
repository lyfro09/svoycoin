import time
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

import discord
from discord.components import _component_factory

from svoycoin.discord_app import create_bot
from svoycoin.discord_ui import custom_id

from .helpers import Fixture


class FakeResponse:
    def __init__(self):
        self.done = False
        self.defer = AsyncMock(side_effect=self.acknowledge)
        self.send_message = AsyncMock(side_effect=self.acknowledge)
        self.send_modal = AsyncMock(side_effect=self.acknowledge)

    def is_done(self):
        return self.done

    async def acknowledge(self, *_args, **_kwargs):
        self.done = True


class FakeInteraction:
    next_id = 2000

    def __init__(self, bot, message_id, *, user=2, guild=1, slash=False, source_view=None):
        self.id = FakeInteraction.next_id
        FakeInteraction.next_id += 1
        self.client = bot
        self.type = discord.InteractionType.application_command if slash else discord.InteractionType.component
        self.guild_id = guild
        self.channel_id = 3
        self.user = SimpleNamespace(id=user, display_name=f"Участник {user}", bot=False,
                                    display_avatar=SimpleNamespace(replace=lambda **kwargs: SimpleNamespace(
                                        read=AsyncMock(side_effect=OSError("test CDN failure")))))
        self.data = {}
        self.source = SimpleNamespace(id=message_id, flags=discord.MessageFlags(),
                                      components=[_component_factory(row) for row in source_view.to_components()]
                                      if source_view else [])
        self.message = None if slash else self.source
        self.response = FakeResponse()
        self.original_response = AsyncMock(return_value=self.source)
        self.delete_original_response = AsyncMock()
        self.followup = SimpleNamespace(send=AsyncMock())
        self.edits = []
        self.content_edits = []
        self.updated = asyncio.Event()
        self.edit_original_response = AsyncMock(side_effect=self.edit)

    async def edit(self, *, attachments=None, view=None, content=None):
        assert self.response.is_done(), "Discord must be acknowledged before a render upload"
        if content is not None:
            self.content_edits.append(content)
            return
        attachment, = attachments
        assert attachment.description is None
        self.edits.append((self.source.id, attachment.fp.read(), view))
        attachment.close()
        self.updated.set()


class OfflineDiscord(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.f = Fixture(spin_seconds=0)
        self.addCleanup(self.f.close)
        self.bot = create_bot(self.f.config, service=self.f.service)
        self.addAsyncCleanup(self.bot.close)

    def png(self, edit, message):
        self.assertEqual(edit[0], message)
        self.assertTrue(edit[1].startswith(b"\x89PNG\r\n\x1a\n"))

    @staticmethod
    def button(view, action):
        return next(item for item in view.children if item.custom_id.endswith(f":{action}"))

    async def dispatch(self, session, action, *, values=(), user=2, message=None):
        event = FakeInteraction(self.bot, session.message_id if message is None else message, user=user)
        await self.bot.handle_control(event, custom_id(session, action), values)
        return event

    async def test_confirmation_sends_gif_then_result_in_same_message(self):
        from svoycoin.panel_settings import PanelSettings
        settings = PanelSettings(self.f.service.storage, self.f.config)
        settings.save("1", "economy", 0, {"spin_seconds": 1}, "2", {})
        self.f.service.clock = time.time
        s = self.f.draft("roulette", "25", "number", "0")
        event = await self.dispatch(s, "confirm")
        gif, png = event.edits
        self.assertEqual(gif[0], s.message_id)
        self.assertTrue(gif[1].startswith(b"GIF89a"))
        self.png(png, s.message_id)
        self.assertTrue(all(item.item.disabled for item in gif[2].children))
        self.assertEqual(self.f.service.get(s.id).result["payout"], 900)

    async def test_real_slash_callbacks_and_public_png_followed_by_private_wrong_owner(self):
        event = FakeInteraction(self.bot, 400, slash=True)
        command = self.bot.tree.get_command("экономика")
        await command.callback(event)
        event.response.defer.assert_awaited_once_with(thinking=True)
        self.png(event.edits[0], 400)
        daily = self.button(event.edits[0][2], "nav_daily")

        stranger = FakeInteraction(self.bot, 400, user=8)
        await daily.callback(stranger)
        stranger.followup.send.assert_awaited_once()
        self.assertEqual(stranger.followup.send.await_args.kwargs, {"ephemeral": True})
        self.assertEqual(stranger.edits, [])

        owner = FakeInteraction(self.bot, 400)
        await daily.callback(owner)
        self.png(owner.edits[0], 400)
        self.assertNotEqual(owner.edits[0][1], event.edits[0][1])
        self.assertEqual(self.f.balance(), 1250)

    async def test_modal_select_confirmation_flip_and_stale_click(self):
        s = self.f.act(self.f.open("casino"), "game_coin")
        select = await self.dispatch(s, "choose", values=["heads"])
        self.png(select.edits[0], s.message_id)
        s = self.f.service.get(s.id)
        prompt = await self.dispatch(s, "stake")
        prompt.response.send_modal.assert_awaited_once()
        prompt.response.defer.assert_not_awaited()
        modal = prompt.response.send_modal.await_args.args[0]
        self.assertEqual(modal.custom_id, custom_id(s, "submit"))
        submit = FakeInteraction(self.bot, s.message_id)
        submit.type = discord.InteractionType.modal_submit
        submit.data = {"custom_id": modal.custom_id, "components": [
            {"type": 18, "component": {"type": 4, "custom_id": "amount", "value": "100"}}
        ]}
        await self.bot.on_interaction(submit)
        submit.response.defer.assert_awaited_once_with(thinking=False)
        self.png(submit.edits[0], s.message_id)
        self.assertFalse(self.button(submit.edits[0][2], "confirm").item.disabled)
        s = self.f.service.get(s.id)

        active = await self.dispatch(s, "confirm")
        self.png(active.edits[0], s.message_id)
        self.assertEqual(self.f.balance(), 900)
        s = self.f.service.get(s.id)
        finish = await self.dispatch(s, "flip")
        self.png(finish.edits[0], s.message_id)
        self.assertTrue(self.button(finish.edits[0][2], "flip").item.disabled)
        self.assertNotEqual(finish.edits[0][1], active.edits[0][1])
        late = await self.dispatch(s, "flip")
        late.followup.send.assert_awaited_once()
        self.assertTrue(late.followup.send.await_args.kwargs["ephemeral"])
        self.assertEqual(self.f.balance(), 1100)

    async def test_deleted_message_recovery_and_dynamic_components_after_restart(self):
        s = self.f.act(self.f.draft("coin", choice="heads"), "confirm")
        first = FakeInteraction(self.bot, 490, slash=True)
        await self.bot.tree.get_command("казино").callback(first)
        self.png(first.edits[0], 490)
        rebound = self.f.service.get(s.id)
        self.assertEqual(rebound.message_id, 490)

        await self.bot.close()
        self.bot = create_bot(self.f.config, service=self.f.restart())
        self.addAsyncCleanup(self.bot.close)
        self.bot.tree.sync = AsyncMock()
        self.bot.wait_until_ready = AsyncMock(side_effect=asyncio.CancelledError)
        await self.bot.setup_hook()
        self.bot.tree.sync.assert_awaited_once()
        view = first.edits[0][2]
        flip = self.button(view, "flip")
        event = FakeInteraction(self.bot, 490, source_view=view)
        event.data = {"custom_id": flip.custom_id, "component_type": 2}
        self.bot._connection._view_store.dispatch_view(2, flip.custom_id, event)
        await asyncio.wait_for(event.updated.wait(), 4)
        self.png(event.edits[0], 490)
        self.assertEqual(self.f.balance(), 1100)

    async def test_failed_edit_preserves_committed_result_and_replay_uses_new_message(self):
        f = self.f
        active = f.act(f.draft("coin", choice="heads"), "confirm")
        event = FakeInteraction(self.bot, active.message_id)
        event.edit_original_response.side_effect = discord.HTTPException(
            SimpleNamespace(status=500, reason="test error"), "test error",
        )
        with self.assertLogs("svoycoin.discord_app", level="WARNING"):
            await self.bot.handle_control(event, custom_id(active, "flip"))
        self.assertEqual(f.balance(), 1100)
        event.followup.send.assert_awaited_once()
        self.assertTrue(event.followup.send.await_args.kwargs["ephemeral"])

        menu = FakeInteraction(self.bot, 436, slash=True)
        await self.bot.slash(menu, "casino")
        last = self.button(menu.edits[0][2], "last")
        click = FakeInteraction(self.bot, 436)
        await last.callback(click)
        self.png(click.edits[0], 436)
        self.assertEqual(f.service.get(active.id).result["payout"], 200)
        self.assertEqual(len(f.ledger("settlement")), 1)

    async def test_roulette_updates_same_message_twice_and_disables_controls(self):
        s = self.f.draft("roulette", "10", "number", "0")
        event = await self.dispatch(s, "confirm")
        self.assertEqual(len(event.edits), 2)
        for edit in event.edits:
            self.png(edit, s.message_id)
            self.assertTrue(all(item.item.disabled for item in edit[2].children))
        self.assertNotEqual(event.edits[0][1], event.edits[1][1])
        self.assertEqual(self.f.balance(), 1350)

    async def test_mines_five_rows_match_grid_and_controls_disable(self):
        s = self.f.act(self.f.draft("mines"), "confirm")
        event = await self.dispatch(s, "cell0")
        _, _, view = event.edits[0]
        self.assertEqual([len(x["components"]) for x in view.to_components()], [4, 4, 4, 4, 1])
        labels = [[item["label"] for item in row["components"]] for row in view.to_components()]
        self.assertEqual(labels, [["A1 ◇", "A2", "A3", "A4"], ["B1", "B2", "B3", "B4"],
                                  ["C1", "C2", "C3", "C4"], ["D1", "D2", "D3", "D4"], ["Забрать"]])
        self.assertIs(self.button(view, "cash").item.style, discord.ButtonStyle.success)
        self.assertTrue(all(item.item.style is discord.ButtonStyle.secondary for item in view.children[:-1]))
        self.assertTrue(self.button(view, "cell0").item.disabled)
        s = self.f.service.get(s.id)
        end = await self.dispatch(s, "cell15")
        self.assertTrue(all(component.item.disabled for component in end.edits[0][2].children))

    async def test_marriage_group_and_profile_settings_update_original(self):
        proposal = FakeInteraction(self.bot, 428, slash=True)
        commands = self.bot.tree.get_command("брак")
        recipient = SimpleNamespace(id=3, bot=False, display_name="Адресат",
                                    display_avatar=proposal.user.display_avatar)
        await commands.get_command("предложить").callback(proposal, recipient)
        self.png(proposal.edits[0], 428)
        accept = self.button(proposal.edits[0][2], "accept")
        reply = FakeInteraction(self.bot, 428, user=3)
        await accept.callback(reply)
        self.png(reply.edits[0], 428)
        self.assertEqual(self.f.service.account(1, 2)["spouse"]["user_id"], 3)
        self.assertTrue(self.button(reply.edits[0][2], "accept").item.disabled)

        profile = FakeInteraction(self.bot, 429, slash=True)
        await self.bot.tree.get_command("профиль").callback(profile)
        settings = self.button(profile.edits[0][2], "settings")
        reply = FakeInteraction(self.bot, 429)
        await settings.callback(reply)
        self.png(reply.edits[0], 429)
        background = self.button(reply.edits[0][2], "background")
        change = FakeInteraction(self.bot, 429, source_view=reply.edits[0][2])
        change.data = {"custom_id": background.custom_id, "component_type": 3, "values": ["paper"]}
        self.bot.add_dynamic_items(type(background))
        self.bot._connection._view_store.dispatch_view(3, background.custom_id, change)
        await asyncio.wait_for(change.updated.wait(), 4)
        self.png(change.edits[0], 429)
        self.assertNotEqual(reply.edits[0][1], change.edits[0][1])
        self.assertEqual(self.f.service.account(1, 2)["style"]["background"], "paper")

    async def test_hub_marriage_accepts_a_resolved_guild_member_from_user_select(self):
        hub = self.f.open("hub")
        overview = await self.dispatch(hub, "nav_marriage")
        view = overview.edits[0][2]
        select = self.button(view, "propose")
        self.assertIsInstance(select.item, discord.ui.UserSelect)
        event = FakeInteraction(self.bot, hub.message_id, source_view=view)
        event._state = self.bot._connection
        event.guild = SimpleNamespace(id=hub.guild_id)
        event.data = {"custom_id": select.custom_id, "component_type": 5, "values": ["3"], "resolved": {
            "users": {"3": {"id": "3", "username": "recipient", "discriminator": "0", "avatar": None}},
            "members": {"3": {"roles": [], "flags": 0, "nick": "Адресат"}},
        }}
        self.bot.add_dynamic_items(type(select))
        self.bot._connection._view_store.dispatch_view(5, select.custom_id, event)
        await asyncio.wait_for(event.updated.wait(), 4)
        self.png(event.edits[0], hub.message_id)
        self.assertEqual(self.f.service.get(hub.id).state["other"], 3)
        self.assertEqual(self.f.service.get(hub.id).kind, "proposal")

    async def test_unavailable_marriage_redirects_reason_to_private_followup(self):
        f = self.f
        f.act(f.open("proposal", other=3), "accept", user=3)
        slash = FakeInteraction(self.bot, 428, slash=True)
        commands = self.bot.tree.get_command("брак")
        await commands.get_command("предложить").callback(slash, SimpleNamespace(id=4, bot=False))
        self.assertEqual(slash.edits, [])
        self.assertEqual(slash.content_edits, ["Карточка недоступна."])
        slash.followup.send.assert_awaited_once_with("Один из участников уже состоит в браке.", ephemeral=True)
        slash.delete_original_response.assert_awaited_once()

    async def test_setup_resolves_expired_games_and_passes_them_to_message_updater(self):
        f = self.f
        active = f.act(f.draft("coin", choice="heads"), "confirm")
        f.now = active.expires_at
        self.bot.tree.sync = AsyncMock()
        self.bot.wait_until_ready = AsyncMock()
        self.bot.publish_expired = AsyncMock()
        await self.bot.setup_hook()
        self.assertEqual(f.balance(), 1100)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.bot.publish_expired.assert_awaited_once()
        finished = self.bot.publish_expired.await_args.args[0]
        self.assertEqual(finished.result["net"], 100)
        self.assertEqual(finished.message_id, active.message_id)

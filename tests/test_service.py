import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase

from svoycoin.economy import UserError

from .helpers import Fixture, race


class Sessions(TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def test_confirm_then_flip_and_ledger(self):
        f = self.f
        active = f.act(f.draft("coin", choice="heads"), "confirm")
        self.assertEqual(active.status, "active")
        self.assertEqual(f.balance(), 900)
        final = f.act(active, "flip")
        self.assertEqual(final.result, {"code": "win", "payout": 200, "net": 100, "balance": 1100, "timed_out": False})
        self.assertEqual([x["delta"] for x in f.ledger("bet") + f.ledger("settlement")], [-100, 200])
        self.assertEqual(f.service.account(1, 2)["stats"]["coin"]["won"], 1)
        with self.assertRaises(UserError):
            f.act(active, "flip")

    def test_concurrent_same_confirm_and_same_flip_only_run_once(self):
        f = self.f
        draft = f.draft("coin", choice="heads")
        with ThreadPoolExecutor(max_workers=2) as pool:
            same_confirm = lambda: f.act(draft, "confirm")
            results = race(pool, same_confirm, same_confirm)
            self.assertEqual(sum(future.exception() is None for future in results), 1)
            self.assertIsInstance(next(future.exception() for future in results if future.exception()), UserError)
            self.assertEqual(f.balance(), 900)
            active = f.service.get(draft.id)
            same_flip = lambda: f.act(active, "flip")
            results = race(pool, same_flip, same_flip)
            self.assertEqual(sum(future.exception() is None for future in results), 1)
        self.assertEqual(f.rng.draws, 1)
        self.assertEqual(f.balance(), 1100)
        self.assertEqual(len(f.ledger("bet")), 1)
        self.assertEqual(len(f.ledger("settlement")), 1)

    def test_different_drafts_cannot_open_two_active_games(self):
        f = self.f
        a, b = f.draft("coin", choice="heads"), f.draft("mines")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = race(pool, lambda: f.act(a, "confirm"), lambda: f.act(b, "confirm"))
            self.assertEqual(sum(future.exception() is None for future in results), 1)
        self.assertEqual(len(f.ledger("bet")), 1)
        self.assertEqual(f.balance(), 900)

    def test_insufficient_balance_leaves_draft_and_journal_intact(self):
        f = self.f
        s = f.draft("coin", "1200", choice="heads")
        with self.assertRaisesRegex(UserError, "недостаточно"):
            f.act(s, "confirm")
        self.assertEqual(f.service.get(s.id), s)
        self.assertEqual(f.balance(), 1000)
        self.assertEqual(f.ledger("bet"), [])
        self.assertEqual(f.rng.draws, 0)

    def test_stake_and_roulette_number_validation(self):
        f = self.f
        s = f.act(f.open("casino"), "game_roulette")
        with self.assertRaises(UserError):
            f.act(s, "confirm")
        s = f.act(s, "choose", "number")
        for values in (("9", "0"), ("10.0", "0"), ("10", "37"), ("10", "-1"), ("10",), ("10001", "0")):
            with self.subTest(values=values), self.assertRaises(UserError):
                f.act(s, "stake", *values)
        ready = f.act(s, "stake", "10", "0")
        self.assertTrue(f.service.draft_ready(ready))
        self.assertEqual(ready.state["number"], 0)

    def test_checks_guild_user_message_action_and_version(self):
        f = self.f
        s = f.open("hub")
        for overrides in ({"guild": 9}, {"user": 9}, {"message": 9}):
            with self.subTest(overrides=overrides), self.assertRaises(UserError):
                f.act(s, "nav_daily", **overrides)
        with self.assertRaises(UserError):
            f.act(s, "flip")
        f.act(s, "nav_balance")
        with self.assertRaises(UserError):
            f.act(s, "nav_daily")
        self.assertEqual(f.ledger("daily"), [])

    def test_recover_preserves_outcome_and_rejects_old_message(self):
        f = self.f
        original = f.act(f.draft("coin", choice="heads"), "confirm")
        f.restart()
        f.rng.side = "tails"
        resumed = f.open("casino")
        self.assertEqual(resumed.id, original.id)
        self.assertNotEqual(resumed.message_id, original.message_id)
        self.assertGreater(resumed.version, original.version)
        self.assertEqual(resumed.state["landed"], "heads")
        with self.assertRaises(UserError):
            f.act(original, "flip")
        final = f.act(resumed, "flip")
        menu = f.open("casino")
        replay = f.act(menu, "last")
        self.assertEqual(replay.result, final.result)
        self.assertEqual(replay.message_id, menu.message_id)
        self.assertEqual(f.rng.draws, 1)
        self.assertEqual(f.balance(), 1100)

    def test_roulette_outcome_is_committed_before_visual_spin_and_survives_restart(self):
        f = self.f
        s = f.act(f.draft("roulette", "25", "number", "0"), "confirm")
        self.assertEqual(s.status, "spinning")
        self.assertEqual(f.service.get(s.id).state["landed"], 0)
        self.assertEqual(f.balance(), 975)
        self.assertEqual(f.service.settle_spin(s.id).status, "spinning")
        f.restart()
        f.rng.number = 17
        f.now = s.expires_at
        final, = f.service.expire()
        self.assertEqual(final.result["payout"], 900)
        self.assertEqual(final.result["balance"], 1875)
        self.assertEqual(f.service.expire(), [])
        self.assertEqual(f.service.settle_spin(s.id).result, final.result)
        self.assertEqual(f.rng.draws, 1)

    def test_roulette_animation_deadline_starts_after_successful_upload(self):
        f = self.f
        s = f.act(f.draft("roulette", "25", "number", "0"), "confirm")
        f.now += f.config.spin_seconds + 1
        self.assertEqual(f.service.expire(), [])
        displayed = f.service.spin_displayed(s)
        self.assertEqual(displayed.expires_at, f.now + f.config.spin_seconds)
        self.assertIsNone(f.service.spin_displayed(s))
        f.now = displayed.expires_at - 1
        self.assertEqual(f.service.expire(), [])
        f.now += 1
        expired, = f.service.expire()
        self.assertEqual(expired.state["landed"], 0)
        self.assertEqual(expired.result["payout"], 900)
        self.assertEqual(f.rng.draws, 1)

    def test_mines_open_cash_and_duplicate_cell(self):
        f = self.f
        s = f.act(f.draft("mines", "101"), "confirm")
        with self.assertRaises(UserError):
            f.act(s, "cash")
        s = f.act(s, "cell0")
        with self.assertRaises(UserError):
            f.act(s, "cell0")
        f.restart()
        s = f.open("casino")
        self.assertEqual(s.state, {"mines": [13, 14, 15], "opened": [0]})
        s = f.act(s, "cell1")
        final = f.act(s, "cash")
        self.assertEqual((final.result["payout"], final.result["net"], f.balance()), (155, 54, 1054))

    def test_mines_hit_and_opening_every_safe_cell(self):
        f = self.f
        s = f.act(f.draft("mines"), "confirm")
        s = f.act(s, "cell15")
        self.assertEqual(s.state["hit"], 15)
        self.assertEqual(s.result["payout"], 0)
        s = f.act(f.draft("mines"), "confirm")
        for i in range(13):
            s = f.act(s, f"cell{i}")
        self.assertEqual(s.result["code"], "cleared")
        self.assertEqual(s.result["payout"], 56000)

    def test_all_timeout_paths_and_idempotent_refunds(self):
        f = self.f
        untouched = f.act(f.draft("mines", user=2), "confirm")
        mines = f.act(f.act(f.draft("mines", user=3), "confirm"), "cell0")
        blackjack = f.act(f.draft("blackjack", user=4), "confirm")
        coin = f.act(f.draft("coin", choice="tails", user=5), "confirm")
        f.now += f.config.game_timeout
        f.restart()
        expired = {s.id: s for s in f.service.expire()}
        self.assertEqual(expired[untouched.id].result["code"], "timeout_refund")
        self.assertEqual(expired[mines.id].result["payout"], 123)
        self.assertEqual(expired[blackjack.id].state["dealer"], ["QS", "6C", "8S"])
        self.assertEqual(expired[blackjack.id].result["payout"], 200)
        self.assertEqual(expired[coin.id].result["payout"], 0)
        self.assertTrue(all(s.result["timed_out"] for s in expired.values()))
        self.assertEqual(f.service.expire(), [])
        self.assertEqual(len(f.ledger("refund")), 1)

    def test_unrecoverable_game_refunds_once(self):
        f = self.f
        s = f.act(f.draft("blackjack"), "confirm")
        with f.service.storage.transaction() as db:
            db.execute("UPDATE sessions SET state='broken JSON' WHERE id=?", (s.id,))
        f.restart()
        recovered = f.open("casino")
        self.assertEqual(recovered.result["code"], "refund")
        self.assertEqual(recovered.result["payout"], 100)
        self.assertEqual(f.balance(), 1000)
        self.assertEqual(f.service.expire(), [])
        self.assertEqual(len(f.ledger("refund")), 1)

    def test_blackjack_deal_hit_stand_and_bust(self):
        f = self.f
        s = f.act(f.draft("blackjack"), "confirm")
        self.assertEqual((s.state["player"], s.state["dealer"]), (["7H", "5D"], ["QS", "6C"]))
        s = f.act(s, "hit")
        self.assertEqual(s.state["player"], ["7H", "5D", "8S"])
        self.assertEqual(len(s.state["deck"]), 47)
        f.restart()
        s = f.open("casino")
        s = f.act(s, "stand")
        self.assertEqual(s.state["dealer"], ["QS", "6C", "2S"])
        self.assertEqual(s.result["payout"], 200)
        s = f.act(f.draft("blackjack"), "confirm")
        s = f.act(f.act(s, "hit"), "hit")
        self.assertEqual(s.result["code"], "bust")
        self.assertEqual(s.result["payout"], 0)

    def test_initial_blackjack_is_settled_in_confirmation(self):
        f = self.f
        f.rng.dealt = ["AS", "QS", "KH", "6C"]
        s = f.act(f.draft("blackjack", "25"), "confirm")
        self.assertEqual(s.result["payout"], 62)
        self.assertEqual((s.result["net"], f.balance()), (37, 1037))
        self.assertEqual(len(f.ledger("bet")), 1)
        self.assertEqual(len(f.ledger("settlement")), 1)


class EconomyAndMarriage(TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def test_daily_once_under_race_and_again_after_cooldown(self):
        f = self.f
        a, b = f.open("hub"), f.open("hub")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = race(pool, lambda: f.act(a, "nav_daily"), lambda: f.act(b, "nav_daily"))
            rewards = sorted(future.result().state["reward"] for future in results)
        self.assertEqual(rewards, [0, 250])
        self.assertEqual(f.balance(), 1250)
        self.assertEqual(len(f.ledger("daily")), 1)
        f.now += f.config.daily_interval
        self.assertEqual(f.open("daily").state["reward"], 250)
        self.assertEqual(f.balance(), 1500)

    def test_duplicate_daily_operation_after_interval(self):
        f = self.f
        f.service.open("daily", 1, 2, 3, 4, "identical")
        f.now += f.config.daily_interval
        duplicate = f.service.open("daily", 1, 2, 3, 5, "identical")
        self.assertEqual(duplicate.state["reward"], 0)
        self.assertEqual(len(f.ledger("daily")), 1)

    def test_ledger_is_immutable_and_wallet_cannot_be_negative(self):
        f = self.f
        f.open("balance")
        for sql in ("UPDATE ledger SET delta=0", "DELETE FROM ledger", "UPDATE wallets SET balance=-1"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                with f.service.storage.transaction() as db:
                    db.execute(sql)
        self.assertEqual(f.balance(), 1000)

    def test_counts_ranking_and_styles_stay_in_guild(self):
        f = self.f
        f.open("daily", guild=1, user=2)
        f.open("balance", guild=1, user=3)
        f.open("balance", guild=2, user=2)
        self.assertEqual([x["user_id"] for x in f.service.economy.leaderboard(1)], [2, 3])
        self.assertEqual(f.service.economy.leaderboard(2), [{"user_id": 2, "balance": 1000}])
        someone = f.open("profile", other=3)
        with self.assertRaises(UserError):
            f.act(someone, "settings")
        s = f.act(f.open("profile"), "settings")
        s = f.act(s, "frame", "copper")
        s = f.act(s, "background", "paper")
        self.assertEqual(f.act(s, "back").kind, "profile")
        f.restart()
        self.assertEqual(f.service.account(1, 2)["style"], {"frame": "copper", "background": "paper"})
        self.assertEqual(f.service.account(2, 2)["style"]["frame"], "acid")

    def test_proposal_authorization_decline_expiry_and_divorce(self):
        f = self.f
        for other, is_bot in ((2, False), (3, True)):
            with self.assertRaises(UserError):
                f.open("proposal", other=other, is_bot=is_bot)
        proposal = f.open("proposal", other=3)
        with self.assertRaises(UserError):
            f.act(proposal, "accept", user=2)
        self.assertEqual(f.act(proposal, "decline", user=3).result["code"], "declined")
        proposal = f.open("proposal", other=3)
        f.now = proposal.expires_at
        with self.assertRaises(UserError):
            f.act(proposal, "accept", user=3)
        self.assertEqual(f.service.expire()[0].result["code"], "expired")
        accepted = f.act(f.open("proposal", other=3), "accept", user=3)
        self.assertEqual(accepted.result["code"], "accepted")
        self.assertEqual(f.service.account(1, 2)["spouse"]["user_id"], 3)
        self.assertIsNone(f.service.account(2, 2)["spouse"])
        with self.assertRaises(UserError):
            f.open("proposal", other=3, user=8)
        f.act(f.open("divorce"), "divorce_no")
        self.assertEqual(f.service.account(1, 3)["spouse"]["user_id"], 2)
        divorced = f.act(f.open("divorce", user=3), "divorce_yes")
        self.assertEqual(divorced.result["code"], "divorced")
        self.assertIsNone(f.service.account(1, 2)["spouse"])
        self.assertIsNone(f.service.account(1, 3)["spouse"])

    def test_parallel_proposals_can_create_only_one_spouse_pair(self):
        f = self.f
        a, b = f.open("proposal", user=2, other=3), f.open("proposal", user=4, other=3)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = race(pool, lambda: f.act(a, "accept", user=3), lambda: f.act(b, "accept", user=3))
            self.assertEqual(sorted(future.result().result["code"] for future in results), ["accepted", "unavailable"])
        with f.service.storage.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM marriages").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM spouses").fetchone()[0], 2)

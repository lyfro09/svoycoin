from unittest import TestCase

from svoycoin import rules


class GameRules(TestCase):
    def test_coin_returns_stake_with_winnings(self):
        for chosen in rules.SIDES:
            for landed in rules.SIDES:
                with self.subTest(chosen=chosen, landed=landed):
                    self.assertEqual(rules.coin_outcome(25, chosen, landed).payout,
                                     50 if chosen == landed else 0)

    def test_all_roulette_sectors_colors_and_parity(self):
        self.assertEqual(len(set(rules.WHEEL)), 37)
        self.assertEqual(rules.WHEEL[0], 0)
        self.assertEqual(len(rules.REDS), 18)
        for number in range(1, 37):
            with self.subTest(number=number):
                color = "red" if number in rules.REDS else "black"
                parity = "odd" if number % 2 else "even"
                for bet in ("red", "black", "odd", "even"):
                    self.assertEqual(rules.roulette_outcome(25, bet, number).payout,
                                     50 if bet in {color, parity} else 0)
                self.assertEqual(rules.roulette_outcome(25, "number", number, number).payout, 900)
                self.assertEqual(rules.roulette_outcome(25, "number", number, 0).payout, 0)

    def test_roulette_zero(self):
        self.assertEqual(rules.roulette_color(0), "green")
        for bet in ("red", "black", "even", "odd"):
            self.assertEqual(rules.roulette_outcome(25, bet, 0).payout, 0)
        self.assertEqual(rules.roulette_outcome(25, "number", 0, 0).payout, 900)
        self.assertEqual(rules.roulette_outcome(25, "number", 0, 17).payout, 0)

    def test_exact_mines_multiplier_and_floored_payout(self):
        self.assertEqual(rules.mines_ratio(3, 0), (1, 1))
        self.assertEqual(rules.mines_ratio(3, 1), (16, 13))
        self.assertEqual(rules.mines_ratio(3, 2), (120, 78))
        self.assertEqual(rules.mines_payout(101, 3, 2), 155)
        self.assertEqual(rules.mines_payout(101, 3, 13), 56560)

    def test_blackjack_ace_and_soft_seventeen(self):
        self.assertEqual(rules.hand_total(["AH", "6H"]), (17, True))
        self.assertEqual(rules.hand_total(["AH", "6H", "8C"]), (15, False))
        self.assertEqual(rules.hand_total(["AH", "AS", "8H"]), (20, True))
        state = {"player": ["10S", "8S"], "dealer": ["AH", "6H"], "deck": ["2D"]}
        self.assertEqual(rules.blackjack_stop(25, state), rules.Outcome("win", 50))
        self.assertEqual(state["deck"], ["2D"])
        self.assertEqual(state["dealer"], ["AH", "6H"])

    def test_blackjack_dealer_draws_below_17_and_pushes(self):
        state = {"player": ["10S", "8S"], "dealer": ["6H", "6D"], "deck": ["9C", "6S"]}
        self.assertEqual(rules.blackjack_stop(25, state), rules.Outcome("push", 25))
        self.assertEqual(state["dealer"], ["6H", "6D", "6S"])
        self.assertEqual(state["deck"], ["9C"])

    def test_blackjack_natural_rounding_and_comparison(self):
        natural = ["AS", "KS"]
        ordinary = ["10H", "5C", "6D"]
        second_natural = ["AH", "QH"]
        self.assertEqual(rules.blackjack_initial(25, natural, ordinary), rules.Outcome("natural", 62))
        self.assertEqual(rules.blackjack_initial(25, ordinary, second_natural), rules.Outcome("dealer_natural", 0))
        self.assertEqual(rules.blackjack_initial(25, natural, second_natural), rules.Outcome("push", 25))
        self.assertIsNone(rules.blackjack_initial(25, ordinary, ["9H", "4C"]))

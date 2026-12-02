from dataclasses import dataclass
from math import comb

GAMES = {
    "coin": "Монетка",
    "mines": "Бомбочки",
    "roulette": "Рулетка",
    "blackjack": "Блэкджек",
}
SIDES = {"heads": "Орёл", "tails": "Решка"}
ROULETTE_BETS = {
    "red": "Красное", "black": "Чёрное", "even": "Чётное",
    "odd": "Нечётное", "number": "Точное число",
}
WHEEL = (0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23,
         10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26)
REDS = frozenset((1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36))
RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
DECK = tuple(rank + suit for suit in "SHDC" for rank in RANKS)


class RuleError(ValueError):
    pass


class CorruptState(ValueError):
    pass


@dataclass(frozen=True)
class Outcome:
    code: str
    payout: int


def coordinate(index):
    return f"{'ABCD'[index // 4]}{index % 4 + 1}"


def coin_outcome(stake, chosen, landed):
    return Outcome("win", 2 * stake) if chosen == landed else Outcome("loss", 0)


def roulette_color(number):
    if number == 0:
        return "green"
    return "red" if number in REDS else "black"


def roulette_outcome(stake, bet, landed, number=None):
    if bet == "number":
        return Outcome("win", stake * 36) if number == landed else Outcome("loss", 0)
    if landed == 0:
        return Outcome("loss", 0)
    parity = "odd" if landed % 2 else "even"
    won = bet in (roulette_color(landed), parity)
    return Outcome("win", 2 * stake) if won else Outcome("loss", 0)


def mines_ratio(mine_count, safe_opened):
    return comb(16, safe_opened), comb(16 - mine_count, safe_opened)


def mines_payout(stake, mine_count, safe_opened):
    numerator, denominator = mines_ratio(mine_count, safe_opened)
    return stake * numerator // denominator


def hand_total(hand):
    ranks = [card[:-1] for card in hand]
    aces = ranks.count("A")
    total = sum(1 if rank == "A" else 10 if rank in ("J", "Q", "K") else int(rank) for rank in ranks)
    return (total + 10, True) if aces and total + 10 <= 21 else (total, False)


def blackjack_natural(hand):
    return len(hand) == 2 and hand_total(hand)[0] == 21


def blackjack_initial(stake, player, dealer):
    player_natural, dealer_natural = blackjack_natural(player), blackjack_natural(dealer)
    if player_natural and dealer_natural:
        return Outcome("push", stake)
    if player_natural:
        return Outcome("natural", stake * 5 // 2)
    if dealer_natural:
        return Outcome("dealer_natural", 0)
    return None


def blackjack_stop(stake, state):
    player, dealer, deck = state["player"], state["dealer"], state["deck"]
    initial = blackjack_initial(stake, player, dealer)
    if initial:
        return initial
    player_total = hand_total(player)[0]
    if player_total > 21:
        return Outcome("bust", 0)
    while hand_total(dealer)[0] < 17:
        dealer.append(deck.pop())
    dealer_total = hand_total(dealer)[0]
    if dealer_total > 21 or player_total > dealer_total:
        return Outcome("win", stake * 2)
    if player_total == dealer_total:
        return Outcome("push", stake)
    return Outcome("loss", 0)


def start(game, stake, draft, mine_count, rng):
    match game:
        case "coin":
            return {"choice": draft["choice"], "landed": rng.choice(tuple(SIDES))}, None
        case "roulette":
            return {"choice": draft["choice"], "number": draft.get("number"),
                    "landed": rng.randrange(37)}, None
        case "mines":
            return {"mines": sorted(rng.sample(range(16), mine_count)), "opened": []}, None
        case "blackjack":
            deck = list(DECK)
            rng.shuffle(deck)
            player, dealer = [], []
            for _ in range(2):
                player.append(deck.pop())
                dealer.append(deck.pop())
            return {"player": player, "dealer": dealer, "deck": deck}, blackjack_initial(stake, player, dealer)
    raise RuleError("Неизвестная игра.")


def validate_active(game, state):
    try:
        match game:
            case "coin":
                valid = state["choice"] in SIDES and state["landed"] in SIDES
            case "roulette":
                valid = (state["choice"] in ROULETTE_BETS and type(state["landed"]) is int and state["landed"] in WHEEL
                         and (state["choice"] != "number" or state["number"] in WHEEL))
            case "mines":
                mines, opened = state["mines"], state["opened"]
                all_cells = mines + opened
                valid = (1 <= len(mines) <= 15 and len(all_cells) < 16
                         and len(set(all_cells)) == len(all_cells)
                         and all(type(cell) is int and cell in range(16) for cell in all_cells))
            case "blackjack":
                player, dealer = state["player"], state["dealer"]
                valid = (len(player) >= 2 and len(dealer) == 2
                         and sorted(player + dealer + state["deck"]) == sorted(DECK)
                         and hand_total(player)[0] <= 21)
            case _:
                valid = False
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise CorruptState(game)


def action(game, stake, state, move):
    match game, move:
        case "coin", "flip":
            return coin_outcome(stake, state["choice"], state["landed"])
        case "roulette", "settle":
            return roulette_outcome(stake, state["choice"], state["landed"], state.get("number"))
        case "mines", "cash" if state["opened"]:
            return Outcome("cash", mines_payout(stake, len(state["mines"]), len(state["opened"])))
        case "mines", "cash":
            raise RuleError("Сначала откройте безопасную клетку.")
        case "mines", cell if cell.startswith("cell"):
            index = int(cell[4:])
            if not 0 <= index < 16 or index in state["opened"]:
                raise RuleError("Эту клетку нельзя открыть.")
            if index in state["mines"]:
                state["hit"] = index
                return Outcome("mine", 0)
            state["opened"].append(index)
            if len(state["opened"]) == 16 - len(state["mines"]):
                return Outcome("cleared", mines_payout(stake, len(state["mines"]), len(state["opened"])))
            return None
        case "blackjack", "hit":
            state["player"].append(state["deck"].pop())
            return Outcome("bust", 0) if hand_total(state["player"])[0] > 21 else None
        case "blackjack", "stand":
            return blackjack_stop(stake, state)
    raise RuleError("Этот ход недоступен.")


def timeout(game, stake, state):
    match game:
        case "mines" if not state["opened"]:
            return Outcome("timeout_refund", stake)
        case "mines":
            return action(game, stake, state, "cash")
        case "blackjack":
            return action(game, stake, state, "stand")
        case "roulette":
            return action(game, stake, state, "settle")
        case "coin":
            return action(game, stake, state, "flip")
    raise CorruptState(game)

"""One server-owned hand of blackjack, played for an in-game weapon."""

from collections.abc import Sequence
from random import Random


RANKS = ('2', '3', '4', '5', '6', '7', '8', '9', '10', 'J', 'Q', 'K', 'A')
VALUES = dict(zip(RANKS, (2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 10, 10, 11)))


def score(hand: Sequence[str]) -> int:
    total = sum(VALUES[rank] for rank in hand)
    aces = hand.count('A')
    while aces and total > 21:
        total -= 10
        aces -= 1
    return total


class Blackjack:
    def __init__(self, rng: Random, turn: int):
        self.deck = list(RANKS) * 4
        rng.shuffle(self.deck)
        self.hand = [self.deck.pop(), self.deck.pop()]
        self.dealer = [self.deck.pop(), self.deck.pop()]
        self.turn = turn
        self.result = None
        if score(self.hand) == 21 or score(self.dealer) == 21:
            self.compare()

    def compare(self):
        player, dealer = score(self.hand), score(self.dealer)
        self.result = 'win' if dealer > 21 or player > dealer else 'push' if player == dealer else 'lose'

    def play(self, action, turn):
        if self.result is not None or type(turn) is not int or turn != self.turn:
            return False
        if action == 'blackjack_hit':
            self.hand.append(self.deck.pop())
        if score(self.hand) > 21:
            self.result = 'lose'
        elif action == 'blackjack_stand' or score(self.hand) == 21:
            while score(self.dealer) < 17:
                self.dealer.append(self.deck.pop())
            self.compare()
        return True

    def snapshot(self):
        dealer = self.dealer.copy() if self.result else [self.dealer[0], None]
        return dict(hand=self.hand.copy(), dealer=dealer, score=score(self.hand),
                    dealer_score=score(self.dealer) if self.result else None,
                    result=self.result, turn=self.turn)

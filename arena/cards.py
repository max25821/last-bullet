"""Consumable duel, survival, and aimed ranged cards."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    kind: str
    name: str
    power: int
    description: str
    color: tuple[int, int, int]
    category: str = "duel"
    weight: int = 10


CARDS = {
    "attack": Card("attack", "АТАКА", 24, "24 урона в дуэли.\nСначала расходуется броня.", (255, 126, 115), weight=22),
    "heavy": Card("heavy", "ТЯЖ. УДАР", 38, "38 урона в дуэли.\nРедкая мощная атака.", (255, 159, 96), weight=8),
    "pierce": Card("pierce", "ПРОБОЙ", 18, "18 урона в дуэли.\nПолностью игнорирует броню.", (245, 183, 110), weight=7),
    "vampire": Card("vampire", "ВАМПИРИЗМ", 20, "20 урона в дуэли.\nЛечит на половину урона HP.", (216, 143, 233), weight=5),
    "shield": Card("shield", "ЗАЩИТА", 28, "Добавляет 28 брони.\nПредел брони — 70.", (110, 198, 255), weight=14),
    "barrier": Card("barrier", "БАРЬЕР", 48, "Добавляет 48 брони.\nПредел брони — 70.", (104, 225, 227), weight=5),
    "heal": Card("heal", "ЛЕЧЕНИЕ", 26, "+26 HP, максимум 100.\nРаботает и вне дуэли.", (182, 235, 132), "heal", 14),
    "medkit": Card("medkit", "АПТЕЧКА", 45, "+45 HP, максимум 100.\nРаботает и вне дуэли.", (122, 231, 167), "heal", 5),
    "adrenaline": Card("adrenaline", "АДРЕНАЛИН", 6, "Бег быстрее на 55% / 6 с.\nПрименяется вне дуэли.", (235, 217, 128), "survival", 4),
    "pistol": Card("pistol", "ПИСТОЛЕТ", 28, "Один выстрел / 750 px.\nВ дуэли: 28 урона.", (244, 201, 117), "ranged", 8),
    "shotgun": Card("shotgun", "ДРОБОВИК", 35, "5 дробин по 7 / 340 px.\nВ дуэли: 35 урона.", (249, 164, 118), "ranged", 4),
    "rifle": Card("rifle", "ВИНТОВКА", 42, "Один выстрел / 1150 px.\nВ дуэли: 42 урона.", (184, 181, 255), "ranged", 2),
    "grenade": Card("grenade", "ГРАНАТА", 40, "Взрыв через 1 секунду.\nВ дуэли: 40 урона.", (241, 144, 160), "ranged", 3),
}
MAX_HAND = 8
MAX_SHIELD = 70
RANGED = frozenset(k for k, card in CARDS.items() if card.category == "ranged")


class Deck:
    """Cards collected in the arena. Played cards move to the discard pile."""

    def __init__(self):
        self.hand: list[str] = ["attack", "attack", "shield"]
        self.discard: list[str] = []

    def add(self, kind):
        if kind not in CARDS or len(self.hand) >= MAX_HAND:
            return False
        self.hand.append(kind)
        return True

    def use(self, slot):
        kind = self.hand.pop(slot)
        self.discard.append(kind)
        return CARDS[kind]

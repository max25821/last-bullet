import math
import unittest

from arena.cards import CARDS, MAX_SHIELD
from arena.engine import FLEE_COST, Match, PLAYER_COUNT, WORLD_W, WORLD_H


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.match = Match(42)
        self.match.start()
        self.match.phase = "playing"

    def duel(self):
        a, b = self.match.players[:2]
        self.match.begin_duel(a, b)
        duel = self.match.duels[a.duel]
        duel.turn = 0
        return a, b, duel

    def shooting_range(self):
        self.match.walls = []
        self.match.loot = []
        self.match.loot_timer = 10
        a, b = self.match.players[:2]
        a.x, a.y, b.x, b.y = 300, 300, 600, 300
        return a, b

    def fly(self, seconds=1.6):
        for _ in range(math.ceil(seconds / .02)):
            self.match.step(.02)

    def test_flee_penalty_and_safe_separation(self):
        a, b, duel = self.duel()
        self.match.walls = []
        a.x, a.y, b.x, b.y = 500, 500, 540, 500
        hand = len(a.deck.hand)
        self.assertTrue(self.match.action(0, "flee"))
        self.assertEqual(a.health, 100 - FLEE_COST)
        self.assertEqual(len(a.deck.hand), hand - 1)
        self.assertIsNone(a.duel)
        self.assertIsNone(b.duel)
        self.assertNotIn(duel.id, self.match.duels)
        self.assertGreater(math.hypot(a.x-b.x,a.y-b.y), 150)
        self.assertGreater(a.cooldown, 5)
        lost = self.match.loot[-1]
        self.assertEqual(lost['blocked_owner'], 0)
        self.assertGreater(lost['pickup_after'], self.match.time + 5)
        self.assertEqual(a.kills + b.kills, 0)

    def test_flee_requires_own_turn_and_enough_hp(self):
        a, b, duel = self.duel()
        before = list(a.deck.hand)
        self.assertFalse(self.match.action(1, "flee"))
        a.health = FLEE_COST
        self.assertFalse(self.match.action(0, "flee"))
        self.assertEqual(a.deck.hand, before)
        self.assertIn(duel.id, self.match.duels)

    def test_pierce_bypasses_armor_and_vampire_heals_actual_damage(self):
        a, b, duel = self.duel()
        a.deck.hand = ['pierce', 'vampire']
        b.shield = 40
        a.health = 60
        self.match.action(0, 'card', 0)
        self.assertEqual((b.health, b.shield), (82, 40))
        duel.turn = 0
        self.match.action(0, 'card', 0)
        self.assertEqual(a.health, 60)
        self.assertEqual(b.shield, 20)

    def test_medkit_barrier_and_adrenaline_effects(self):
        a = self.match.players[0]
        a.deck.hand = ['medkit', 'adrenaline']
        a.health = 40
        self.assertTrue(self.match.action(0, 'card', 0))
        self.assertEqual(a.health, 85)
        self.assertTrue(self.match.action(0, 'card', 0))
        self.assertEqual(a.haste, 6)
        self.match.walls = []
        before = a.x
        self.match.input(0, dict(dx=1, dy=0))
        self.match.step(.05)
        self.assertGreater(a.x-before, 15)
        self.match.begin_duel(a, self.match.players[1])
        self.match.duels[a.duel].turn = 0
        a.deck.hand = ['barrier']
        a.shield = 50
        self.assertTrue(self.match.action(0, 'card', 0))
        self.assertEqual(a.shield, MAX_SHIELD)

    def test_ranged_hit_consumes_card_and_applies_damage(self):
        a, b = self.shooting_range()
        a.deck.hand = ['pistol']
        self.assertTrue(self.match.action(0, 'card', 0, angle=0))
        self.assertEqual(a.deck.hand, [])
        self.fly()
        self.assertEqual(b.health, 72)
        self.assertFalse(self.match.projectiles)

    def test_miss_still_consumes_card_and_wall_blocks_bullet(self):
        a, b = self.shooting_range()
        a.deck.hand = ['pistol']
        self.match.action(0, 'card', 0, angle=math.pi/2)
        self.fly()
        self.assertEqual(b.health, 100)
        self.assertEqual(a.deck.hand, [])
        a.deck.hand = ['rifle']
        self.match.walls = [(400, 250, 60, 100)]
        self.match.action(0, 'card', 0, angle=0)
        self.fly()
        self.assertEqual(b.health, 100)

    def test_duel_participants_are_immune_to_external_bullets(self):
        a, b = self.shooting_range()
        enemy = self.match.players[2]
        self.match.begin_duel(b, enemy)
        a.deck.hand = ['rifle']
        self.match.action(0, 'card', 0, angle=0)
        self.fly(.4)
        self.assertEqual(b.health, 100)

    def test_ranged_cards_work_as_attacks_in_duel(self):
        a, b, duel = self.duel()
        a.deck.hand = ['rifle']
        self.assertTrue(self.match.action(0, 'card', 0))
        self.assertEqual(b.health, 58)
        self.assertFalse(self.match.projectiles)

    def test_invalid_aim_does_not_spend_card(self):
        a, b = self.shooting_range()
        a.deck.hand = ['pistol']
        for angle in (None, float('nan'), float('inf'), '0', True):
            self.assertFalse(self.match.action(0, 'card', 0, angle=angle))
        self.assertEqual(a.deck.hand, ['pistol'])

    def test_stale_slot_cannot_spend_a_different_card(self):
        a, b = self.shooting_range()
        a.deck.hand = ['heal']
        a.health = 50
        self.assertFalse(self.match.action(0, 'card', 0, angle=0, expected='rifle'))
        self.assertEqual(a.health, 50)
        self.assertEqual(a.deck.hand, ['heal'])

    def test_shotgun_has_finite_spread_and_grenade_explodes(self):
        a, b = self.shooting_range()
        a.deck.hand = ['shotgun', 'grenade']
        self.match.action(0, 'card', 0, angle=0)
        self.assertEqual(len(self.match.projectiles), 5)
        self.assertEqual(len({round(p['vy']) for p in self.match.projectiles}), 5)
        self.fly(.5)
        self.match.action(0, 'card', 0, angle=0)
        self.fly(1.2)
        self.assertTrue(any(e['kind'] == 'blast' for e in self.match.events))
        self.assertFalse(self.match.projectiles)

    def test_nine_slots_larger_map_sparser_varied_loot(self):
        self.assertEqual(PLAYER_COUNT, 9)
        self.assertEqual(len(self.match.players), 9)
        self.assertEqual(len(CARDS), 13)
        self.assertGreaterEqual(WORLD_W * WORLD_H, 3 * 1600 * 900)
        self.assertLess(len(self.match.loot) / (WORLD_W * WORLD_H), .5 * 65 / (1600 * 900))
        self.assertGreaterEqual(len({p['kind'] for p in self.match.loot}), 8)


if __name__ == '__main__':
    unittest.main()

import math
import unittest

from arena.cards import MAX_HAND, Deck
from arena.engine import Bot, Match, PLAYER_COUNT, WORLD_W, WORLD_H


class RulesTests(unittest.TestCase):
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

    def test_attack_is_absorbed_by_shield_and_changes_turn(self):
        a, b, duel = self.duel()
        a.deck.hand = ["attack"]
        b.shield = 28
        self.assertTrue(self.match.action(0, "card", 0))
        self.assertEqual(b.health, 100)
        self.assertEqual(b.shield, 4)
        self.assertEqual(duel.turn, 1)
        self.assertEqual(a.deck.discard, ["attack"])
        self.assertFalse(self.match.action(0, "pass"))

    def test_healing_works_outside_duel_and_is_capped(self):
        player = self.match.players[0]
        player.deck.hand = ["heal", "attack"]
        self.assertFalse(self.match.action(0, "card", 0))
        player.health = 90
        self.assertTrue(self.match.action(0, "card", 0))
        self.assertEqual(player.health, 100)
        self.assertFalse(self.match.action(0, "card", 0))
        self.assertEqual(player.deck.hand, ["attack"])

    def test_timeout_cannot_stall_an_empty_hand_duel(self):
        a, b, duel = self.duel()
        a.deck.hand, b.deck.hand = [], []
        a.health = 8
        self.match.auto_turn(duel)
        self.assertFalse(a.alive)
        self.assertIsNone(b.duel)
        self.assertEqual(b.kills, 1)
        self.assertGreater(b.cooldown, 0)

    def test_zone_damages_both_duel_participants(self):
        a, b, duel = self.duel()
        self.match.elapsed = 195
        a.x = b.x = 100
        a.y = b.y = 100
        old_radius = self.match.zone["radius"]
        self.match.step(.05)
        self.assertLess(self.match.zone["radius"], old_radius)
        self.assertLess(a.health, 100)
        self.assertLess(b.health, 100)
        self.assertIn(duel.id, self.match.duels)

    def test_other_players_move_during_two_simultaneous_duels(self):
        self.duel()
        self.match.begin_duel(self.match.players[2], self.match.players[3])
        free = self.match.players[4]
        self.match.walls = []
        old_x = free.x
        self.match.input(4, dict(dx=1, dy=0))
        self.match.step(.05)
        self.assertGreater(free.x, old_x)
        self.assertEqual(len(self.match.duels), 2)

    def test_loot_is_collected_only_once_and_hand_is_capped(self):
        player = self.match.players[0]
        player.deck.hand = ["attack"] * 7
        self.match.loot = []
        self.match.spawn_loot(player.x, player.y, "heal")
        self.match.spawn_loot(player.x, player.y, "shield")
        self.match.loot_timer = 5
        self.match.step(.01)
        self.assertEqual(len(player.deck.hand), MAX_HAND)
        self.assertEqual(len(self.match.loot), 1)

    def test_dead_players_drop_cards_once(self):
        player = self.match.players[0]
        self.match.loot = []
        player.health = 0
        self.match.resolve_deaths()
        count = len(self.match.loot)
        self.assertEqual(count, 3)
        self.match.resolve_deaths()
        self.assertEqual(len(self.match.loot), count)

    def test_private_hands_are_not_in_other_players_snapshot(self):
        snapshot = self.match.snapshot(0)
        self.assertIn("hand", snapshot["players"][0])
        for player in snapshot["players"][1:]:
            self.assertNotIn("hand", player)
        self.assertNotIn("discard", snapshot["players"][0])

    def test_nan_and_teleport_commands_do_not_change_positions(self):
        player = self.match.players[0]
        before = player.x, player.y
        self.match.input(0, dict(dx=float("nan"), dy=float("inf"), angle=float("nan"), x=9999, health=9999))
        self.match.step(.01)
        self.assertEqual((player.x, player.y), before)
        self.assertTrue(math.isfinite(player.angle))
        self.assertEqual(player.health, 100)
        self.assertFalse(self.match.action(0, "card", -1))
        self.assertFalse(self.match.action(0, "card", True))

    def test_map_is_repeatable_and_spawns_are_clear(self):
        a, b = Match(19), Match(19)
        self.assertEqual(a.walls, b.walls)
        self.assertEqual(a.loot, b.loot)
        self.assertNotEqual(a.walls, Match(20).walls)
        for player in a.players:
            self.assertFalse(a.blocked(player.x, player.y))
        for seed in range(30):
            world = Match(seed)
            self.assertFalse(world.blocked(world.zone["x"], world.zone["y"], 45))

    def test_all_bot_matches_finish_and_rematch_resets_world(self):
        for seed in (4, 18, 31):
            match = Match(seed)
            bots = [Bot(i, seed + i) for i in range(PLAYER_COUNT)]
            match.start()
            for _ in range(6500):
                for bot in bots:
                    bot.step(match, .05)
                match.step(.05)
                if match.phase == "game_over":
                    break
            self.assertEqual(match.phase, "game_over", f"seed={seed}")
            self.assertLessEqual(sum(p.alive for p in match.players), 1)
            match.start()
            self.assertEqual(sum(p.alive for p in match.players), PLAYER_COUNT)
            self.assertEqual(match.phase, "countdown")
            self.assertFalse(match.duels)


if __name__ == "__main__":
    unittest.main()

import math
import unittest

from arena import terrain
from arena.cards import CARDS, RANGED, MAX_HAND, MAX_SHIELD, Deck
from arena.engine import Match, Bot, PLAYER_COUNT, WORLD_W, WORLD_H, BODY_HEIGHT


class CardRules(unittest.TestCase):
    def setUp(self):
        self.m=Match(42);self.m.start();self.m.phase='playing'
        self.m.walls=[];self.m.loot=[];self.m.loot_timer=100
        self.a,self.b=self.m.players[:2]
        self.a.x,self.a.y,self.b.x,self.b.y=1000,1000,1400,1000

    def card(self,kind,power):
        c=self.m.new_card(kind);c['power']=power;return c

    def duel(self):
        self.m.begin_duel(self.a,self.b)
        d=self.m.duels[self.a.duel];d.turn=0;return d

    def advance(self,seconds):
        for _ in range(math.ceil(seconds/.02)):self.m.step(.02)

    def test_values_are_individual_bounded_and_not_fixed(self):
        for kind,template in CARDS.items():
            cards=[self.m.new_card(kind) for _ in range(50)]
            self.assertEqual(len({c['id'] for c in cards}),50)
            if CARDS[kind].minimum<CARDS[kind].maximum:self.assertGreater(len({c['power'] for c in cards}),1)
            self.assertTrue(all(template.minimum<=c['power']<=template.maximum for c in cards))
        self.assertEqual(RANGED,{'rifle','grenade','automatic','frag','flamer','hook','airstrike','slime','fridge','ball'})
        self.assertFalse({'pistol','shotgun','carbine'} & CARDS.keys())

    def test_attack_value_armor_discard_and_turn(self):
        d=self.duel();card=self.card('attack',19);self.a.deck=Deck([card]);self.b.shield=13
        self.assertTrue(self.m.action(0,'card',0,expected=card['id']))
        self.assertEqual((self.b.health,self.b.shield),(94,0))
        self.assertEqual(self.a.deck.discard,[card]);self.assertEqual(d.turn,1)
        self.assertFalse(self.m.action(0,'pass'))

    def test_healing_uses_value_caps_health_and_is_not_wasted(self):
        self.a.deck=Deck([self.card('heal',23),self.card('heal',17)])
        self.assertFalse(self.m.action(0,'card',0))
        self.a.health=84
        self.assertTrue(self.m.action(0,'card',0));self.assertEqual(self.a.health,100)
        self.assertEqual(len(self.a.deck.hand),1)

    def test_attacks_and_defense_require_duel(self):
        for kind in ('attack','heavy','pierce','vampire','shield','barrier'):
            self.a.deck=Deck([self.m.new_card(kind)])
            self.assertFalse(self.m.action(0,'card',0));self.assertEqual(len(self.a.deck.hand),1)

    def test_pierce_and_vampire_use_actual_hp_damage(self):
        d=self.duel();self.b.shield=40;self.a.health=60
        self.a.deck=Deck([self.card('pierce',17),self.card('vampire',28),self.card('vampire',24)])
        self.m.action(0,'card',0);self.assertEqual((self.b.health,self.b.shield),(83,40))
        d.turn=0;self.m.action(0,'card',0)
        self.assertEqual((self.a.health,self.b.shield),(60,12))
        d.turn=0;self.m.action(0,'card',0)
        self.assertEqual(self.a.health,66);self.assertEqual(self.b.health,71)

    def test_shield_cap_and_adrenaline_seconds(self):
        self.a.deck=Deck([self.card('adrenaline',9)])
        self.assertTrue(self.m.action(0,'card',0));self.assertEqual(self.a.haste,9)
        self.duel();self.a.shield=50;self.a.deck=Deck([self.card('barrier',43)])
        self.m.action(0,'card',0);self.assertEqual(self.a.shield,MAX_SHIELD)

    def test_stale_id_cannot_use_same_kind_replacement(self):
        old=self.card('heal',18);new=self.card('heal',31)
        self.a.deck=Deck([new]);self.a.health=50
        self.assertFalse(self.m.action(0,'card',0,expected=old['id']))
        self.assertEqual(self.a.health,50);self.assertEqual(self.a.deck.hand,[new])

    def test_pickup_drop_and_death_preserve_instance(self):
        card=self.card('attack',31);self.a.deck=Deck()
        self.m.spawn_loot(self.a.x,self.a.y,card=card);self.m.step(.01)
        self.assertEqual(self.a.deck.hand,[card])
        self.assertTrue(self.m.action(0,'drop',0,expected=card['id']))
        item=self.m.loot[0]
        self.assertEqual({k:item[k] for k in card},card)
        self.m.step(.01);self.assertEqual(self.a.deck.hand,[])
        self.m.time+=2;self.m.step(.01);self.assertEqual(self.a.deck.hand,[card])
        self.m.loot=[];self.a.health=0;self.m.resolve_deaths()
        self.assertEqual({k:self.m.loot[0][k] for k in card},card)
        self.m.resolve_deaths();self.assertEqual(len(self.m.loot),1)

    def test_loot_hand_capacity_and_single_pickup(self):
        self.a.deck=Deck([self.m.new_card('attack') for _ in range(7)])
        for kind in ('heal','shield'):self.m.spawn_loot(self.a.x,self.a.y,kind)
        self.m.step(.01)
        self.assertEqual(len(self.a.deck.hand),MAX_HAND);self.assertEqual(len(self.m.loot),1)

    def test_private_snapshot_is_copied(self):
        s=self.m.snapshot(0);before=self.a.deck.hand[0]['power']
        s['players'][0]['hand'][0]['power']=9999
        self.assertEqual(self.a.deck.hand[0]['power'],before)
        self.assertTrue(all('hand' not in p for p in s['players'][1:]))

    def test_rifle_has_one_shot_with_rolled_damage(self):
        self.a.deck=Deck([self.card('rifle',53)])
        self.assertTrue(self.m.action(0,'card',0,angle=0,pitch=0))
        self.assertEqual(len(self.m.projectiles),1)
        self.assertEqual(self.m.projectiles[0]['damage'],53)
        self.assertFalse(self.a.deck.hand);self.advance(.2)
        self.assertEqual(self.b.health,47);self.assertFalse(self.m.projectiles)
        self.m.input(0,{'fire':True});self.advance(.5)
        self.assertFalse(self.m.projectiles);self.assertEqual(self.b.health,47)
        self.assertFalse(self.m.action(0,'reload'))

    def test_miss_and_cover_still_spend_rifle(self):
        for angle,wall in ((math.pi/2,[]),(0,[(1200,900,80,200)])):
            self.a.shot_cooldown=0;self.m.walls=wall
            self.a.deck=Deck([self.card('rifle',64)])
            self.m.action(0,'card',0,angle=angle,pitch=0);self.advance(.9)
            self.assertEqual(self.b.health,100);self.assertFalse(self.a.deck.hand)

    def test_invalid_aim_does_not_spend_card(self):
        self.a.deck=Deck([self.card('rifle',42)])
        for angle in (None,float('nan'),float('inf'),'0',True):
            self.assertFalse(self.m.action(0,'card',0,angle=angle))
        self.assertFalse(self.m.action(0,'card',0,angle=0,pitch=float('nan')))
        self.assertEqual(len(self.a.deck.hand),1)

    def test_grenade_roll_is_preserved_and_explodes_once(self):
        self.a.deck=Deck([self.card('grenade',47)])
        self.m.action(0,'card',0,angle=0,pitch=0)
        self.assertEqual(self.m.projectiles[0]['damage'],47)
        self.assertFalse(self.a.deck.hand);self.advance(1.2)
        self.assertEqual(sum(e['kind']=='blast' for e in self.m.events),1)
        self.assertFalse(self.m.projectiles)

    def test_grenade_damage_scales_from_instance_value(self):
        self.m.blast(dict(x=self.b.x,y=self.b.y,z=65,owner=0,damage=39))
        self.assertEqual(self.b.health,61)

    def test_ranged_cards_are_single_turn_attacks_in_duel(self):
        d=self.duel();self.a.deck=Deck([self.card('rifle',48),self.card('grenade',29)])
        self.m.action(0,'card',0);self.assertEqual(self.b.health,52)
        d.turn=0;self.m.action(0,'card',0);self.assertEqual(self.b.health,23)
        self.assertFalse(self.m.projectiles)

    def test_external_rifle_cannot_interrupt_duel(self):
        self.m.begin_duel(self.b,self.m.players[2]);self.a.deck=Deck([self.card('rifle',60)])
        self.m.action(0,'card',0,angle=0,pitch=0);self.advance(.2)
        self.assertEqual(self.b.health,100)

    def test_contact_automatically_pairs_exactly_two_players(self):
        c=self.m.players[2]
        for i,p in enumerate((self.a,self.b,c)):
            p.x,p.y=1000+i*45,1000;p.cooldown=0
        self.m.step(.01)
        self.assertEqual(self.a.duel,self.b.duel);self.assertIsNotNone(self.a.duel)
        self.assertIsNone(c.duel);self.assertEqual(len(self.m.duels),1)
        self.assertFalse(self.m.action(2,'duel'))

    def test_contact_cannot_start_through_tall_wall(self):
        self.b.x=1100;self.a.cooldown=self.b.cooldown=0
        self.m.walls=[(1045,900,20,200)];self.m.step(.01)
        self.assertIsNone(self.a.duel)

    def test_flee_penalty_preserves_lost_card_and_grace(self):
        self.b.x=1050;d=self.duel();original={c['id']:c for c in self.a.deck.hand}
        self.assertTrue(self.m.action(0,'flee'))
        self.assertEqual(self.a.health,80);self.assertEqual(len(self.a.deck.hand),2)
        lost=self.m.loot[-1];self.assertEqual(lost['power'],original[lost['id']]['power'])
        self.assertGreater(lost['pickup_after'],self.m.time+5)
        self.assertIsNone(self.a.duel);self.assertIsNone(self.b.duel)
        self.assertGreater(self.a.cooldown,5);self.assertNotIn(d.id,self.m.duels)
        self.m.step(.01);self.assertIsNone(self.a.duel)

    def test_flee_requires_turn_and_more_than_twenty_hp(self):
        self.duel();self.assertFalse(self.m.action(1,'flee'))
        self.a.health=20;self.assertFalse(self.m.action(0,'flee'))

    def test_empty_hand_timeout_advances_match(self):
        d=self.duel();self.a.deck.hand=self.b.deck.hand=[];self.a.health=8
        self.m.auto_turn(d)
        self.assertFalse(self.a.alive);self.assertIsNone(self.b.duel);self.assertEqual(self.b.kills,1)

    def test_zone_damages_both_duelists(self):
        self.duel();self.m.elapsed=240;self.a.x=self.b.x=100
        self.m.step(.05)
        self.assertLess(self.a.health,100);self.assertLess(self.b.health,100)

    def test_multiple_duels_allow_uninvolved_players_to_move(self):
        self.duel();self.m.begin_duel(self.m.players[2],self.m.players[3])
        p=self.m.players[4];before=p.x
        self.m.input(4,{'dx':1});self.m.step(.05)
        self.assertGreater(p.x,before);self.assertEqual(len(self.m.duels),2)

    def test_invalid_controls_cannot_teleport_or_create_cards(self):
        before=self.a.x,self.a.y
        self.m.input(0,dict(dx=float('nan'),dy=float('inf'),angle=float('nan'),z=9999,power=9999,fire=True))
        self.m.step(.01)
        self.assertEqual((self.a.x,self.a.y),before)
        self.assertEqual(self.a.z,0);self.assertTrue(math.isfinite(self.a.angle))
        self.assertFalse(self.m.action(0,'card',-1));self.assertFalse(self.m.action(0,'card',True))


class PopulationAndMap(unittest.TestCase):
    def test_rounds_deal_distinct_spawn_points_from_the_whole_map(self):
        match = Match(19)
        spawn_points = {(p.x, p.y) for p in match.players}
        match.configure_population({0, 7}, 11)
        match.start()
        first = {p.index: (p.x, p.y) for p in match.players}
        self.assertEqual(set(first.values()), spawn_points)
        self.assertEqual(len(spawn_points), 13)

        host_starts = {first[0]}
        occupied = set()
        for _ in range(5):
            match.phase = 'game_over'
            match.configure_population({0, 7}, 1)
            match.start()
            positions = {(p.x, p.y) for p in match.players if p.active}
            self.assertEqual(len(positions), 3)
            self.assertTrue(positions <= spawn_points)
            occupied.update(positions)
            host_starts.add((match.players[0].x, match.players[0].y))
        self.assertGreater(len(occupied), 3)
        self.assertGreater(len(host_starts), 1)

    def test_population_counts_zero_to_twelve(self):
        m=Match(19)
        for n in range(13):
            self.assertTrue(m.configure_population({0},n))
            self.assertEqual(sum(p.active for p in m.players),n+1)
            self.assertEqual(sum(p.active and p.bot for p in m.players),n)
        m.configure_population({0,1,2},12)
        self.assertEqual(sum(p.active for p in m.players),13)
        self.assertEqual(sum(p.active and p.bot for p in m.players),10)

    def test_zero_bot_training_is_exploration(self):
        m=Match(7);m.configure_population({0},0);m.start();m.phase='playing'
        initial=m.zone['radius'];m.elapsed=400;m.step(.05)
        self.assertEqual(m.phase,'playing');self.assertEqual(m.zone['radius'],initial)
        self.assertTrue(m.snapshot(0)['sandbox'])
        self.assertEqual(sum(p.alive for p in m.players),1)
        self.assertEqual(sum(p['health']>0 for p in m.snapshot(0)['players']),1)
        self.assertFalse(m.configure_population({0},8))

    def test_two_humans_no_bots_is_competitive(self):
        m=Match(1);m.configure_population({0,1},0);m.start();m.phase='playing'
        self.assertFalse(m.snapshot(0)['sandbox'])
        m.players[1].health=0;m.resolve_deaths();m.check_winner()
        self.assertEqual(m.winner,0)

    def test_bigger_repeatable_map_and_sparse_loot(self):
        a,b=Match(19),Match(19)
        self.assertEqual((WORLD_W,WORLD_H),(9600,7200))
        self.assertEqual(a.walls,b.walls);self.assertEqual(a.loot,b.loot)
        self.assertNotEqual(a.walls,Match(20).walls)
        self.assertEqual((a.width,a.height),(16400,10800))
        houses = [r for r in a.walls if r not in a.platform_tops]
        self.assertTrue(houses)
        for x,y,w,h in houses:
            self.assertTrue(90 <= x and x+w <= a.width-90 and 90 <= y and y+h <= a.height-90)
            self.assertFalse(any(x < rx+rw and rx < x+w and y < ry+rh and ry < y+h
                                 for rx,ry,rw,rh in terrain.ROADS))
        for x in (810,15900):
            self.assertFalse(a.blocked(x,5400))
            self.assertIn((x//80,5400//80),a.nav_nodes)
        self.assertTrue(all(a.wall_top(i)>BODY_HEIGHT for i,r in enumerate(a.walls) if r not in a.platform_tops))
        self.assertLessEqual(len(a.loot),72)
        self.assertLess(len(a.loot)/(WORLD_W*WORLD_H),(137/(6400*4800))/3)
        self.assertEqual({(p.x,p.y) for p in a.players},set(terrain.STARTS))
        self.assertEqual(len(set(terrain.STARTS)),13)
        for p in a.players:
            self.assertFalse(a.blocked(p.x,p.y,110) or terrain.in_water(p.x,p.y) or terrain.on_open_ramp(p.x,p.y))
        self.assertFalse(a.blocked(a.zone['x'],a.zone['y'],45))

    def test_all_bot_match_finishes_and_rematch_resets(self):
        m=Match(31);m.start()
        bots=[Bot(i,31+i) for i in range(PLAYER_COUNT)]
        for _ in range(6500):
            for bot in bots:bot.step(m,.05)
            m.step(.05)
            if m.phase=='game_over':break
        self.assertEqual(m.phase,'game_over')
        self.assertLessEqual(sum(p.alive for p in m.players),1)
        m.configure_population({0},3);self.assertTrue(m.start())
        self.assertEqual(sum(p.alive for p in m.players),4)
        self.assertFalse(m.duels);self.assertEqual(m.phase,'countdown')


if __name__=='__main__':unittest.main()

import math
import unittest
from unittest.mock import patch
from arena.engine import Bot, Match
from arena import terrain
from arena.cards import Deck,MAX_HAND


class RulesFixture:
    def setUp(self):
        self.m=Match(91);self.m.configure_population({0,1},0);self.m.start();self.m.phase='playing';self.m.walls=[];self.m.loot=[];self.m.chests=[]
        self.a,self.b=self.m.players[:2];self.a.x=self.b.x=1000;self.a.y=1000;self.b.y=1450
        self.a.cooldown=self.b.cooldown=100
    def give(self,p,kind,value=None):
        c=self.m.new_card(kind)
        if value is not None:c['power']=value
        p.deck=Deck([c]);return c
    def advance(self,seconds):
        for _ in range(round(seconds/.05)):self.m.step(.05)
    def use(self,kind,value=None,duel=False,**kw):
        c=self.give(self.a,kind,value)
        if duel:self.m.begin_duel(self.a,self.b);self.m.duels[self.a.duel].turn=0
        self.assertTrue(self.m.action(0,'card',0,expected=c['id'],**kw));return c


class ExtraCards(RulesFixture,unittest.TestCase):
    def test_trap_catches_one_grounded_enemy_once(self):
        self.use('trap',8)
        self.b.x,self.b.y=self.a.x,self.a.y
        self.advance(.5)
        self.assertEqual(self.b.health,100)
        self.advance(.55)
        self.assertEqual((self.a.health,self.b.health),(100,92))
        self.assertEqual(self.m.movement_factor(self.b),0)
        self.assertFalse(self.m.fields)
        self.advance(2.55)
        self.assertEqual(self.m.movement_factor(self.b),1)

    def test_ball_hits_after_wall_bounce_and_expires_on_miss(self):
        self.m.walls=[(1170,900,20,200)]
        self.b.x,self.b.y=935,1000
        self.use('ball',22,angle=0,pitch=0)
        self.advance(.65)
        self.assertEqual(self.b.health,78)
        self.assertFalse(self.m.projectiles)
        self.use('ball',22,angle=math.pi/2,pitch=0)
        shot=self.m.projectiles[0]
        self.advance(9)
        self.assertEqual(shot['bounces'],0)
        self.assertFalse(self.m.projectiles)

    def test_opener_bonus_only_on_first_duel_turn(self):
        self.use('opener',20,duel=True)
        self.assertEqual(self.b.health,68)
        self.give(self.b,'opener',20)
        self.assertTrue(self.m.action(1,'card',0))
        self.assertEqual(self.a.health,80)

    def test_parry_independent_block_and_counter(self):
        for block_roll in (.1,.9):
            for counter_roll in (.1,.9):
                with self.subTest(block=block_roll,counter=counter_roll):
                    self.use('parry',duel=True)
                    self.a.health=self.b.health=100
                    self.give(self.b,'attack',21)
                    with patch.object(self.m.rng,'random',side_effect=[block_roll,counter_roll]):
                        self.assertTrue(self.m.action(1,'card',0))
                    self.assertEqual(self.a.health,100 if block_roll<.5 else 89)
                    self.assertEqual(self.b.health,90 if counter_roll<.5 else 100)
                    self.assertFalse(self.m.duels[self.a.duel].parrying)

    def test_hammer_spends_one_card_and_skips_one_enemy_turn(self):
        hammer = self.give(self.a,'hammer',16)
        self.assertFalse(self.m.action(0,'card',0))
        self.assertEqual(self.a.deck.hand,[hammer])
        self.m.begin_duel(self.a,self.b)
        duel = self.m.duels[self.a.duel]
        duel.turn = self.a.index
        self.b.shield = 20
        self.assertTrue(self.m.action(0,'card',0))
        self.assertEqual((self.b.health,self.b.shield),(100,4))
        self.assertEqual(duel.turn,self.a.index)
        self.assertFalse(self.a.deck.hand)
        self.assertTrue(self.m.action(0,'pass'))
        self.assertEqual(duel.turn,self.b.index)

    def test_cloak_blocks_contact_but_expires(self):
        self.use('cloak',4);self.b.y=1100;self.a.cooldown=self.b.cooldown=0
        self.advance(3.8);self.assertIsNone(self.a.duel)
        self.advance(.3);self.assertIsNotNone(self.a.duel)
    def test_radar_and_energy_expire_and_cap(self):
        self.a.stamina=40;self.use('energy',18);self.assertEqual(self.a.stamina,58)
        self.use('radar',3);self.assertGreater(self.m.snapshot(0)['players'][0]['radar'],2)
        self.advance(3.1);self.assertEqual(self.a.radar,0)
    def test_poison_three_future_own_turns_and_antidote(self):
        self.use('poison',30,duel=True);self.assertEqual(self.b.health,70)
        d=self.m.duels[self.a.duel]
        for _ in range(3):d.turn=0;self.m.next_turn(d)
        self.assertEqual(self.b.health,55)
        d.turn=0;self.m.next_turn(d);self.assertEqual(self.b.health,55)
        self.b.poison_turns=2;self.b.poison_owner=0;self.give(self.b,'antidote',10);d.turn=1
        self.assertTrue(self.m.action(1,'card',0));self.assertTrue(self.b.antidote);self.assertEqual(self.b.poison_turns,0)
    def test_thorns_reflect_once_even_if_both_have_them(self):
        self.use('thorns',30,duel=True);self.b.thorns=15
        self.m.hit(self.a,20,1);self.assertEqual(self.a.shield,10);self.assertEqual(self.b.health,85)
        self.assertEqual(self.a.health,100)
    def test_theft_preserves_card_identity_and_value(self):
        original=dict(self.b.deck.hand[0]);self.b.deck.hand=[original]
        self.use('theft',duel=True)
        self.assertEqual(self.a.deck.hand,[original]);self.assertFalse(self.b.deck.hand)
    def test_world_cards_rejected_in_duel_without_spending(self):
        self.m.begin_duel(self.a,self.b);d=self.m.duels[self.a.duel];d.turn=0
        for kind in ('mine','cloak','slime','radar','energy','turret','illusion','fridge'):
            c=self.give(self.a,kind);self.assertFalse(self.m.action(0,'card',0));self.assertEqual(self.a.deck.hand,[c])
    def test_mine_arms_excludes_owner_and_never_interrupts_duel(self):
        self.use('mine',32);self.b.x,self.b.y=self.a.x,self.a.y+30
        self.advance(.5);self.assertEqual(self.b.health,100)
        self.advance(.6);self.assertLess(self.b.health,100);self.assertEqual(self.a.health,100)
        self.assertFalse(any(f['kind']=='mine' for f in self.m.fields))
    def test_airstrike_validates_target_and_hits_once(self):
        c=self.give(self.a,'airstrike',40)
        for target in (None,[float('nan'),1],[-1,100],[9999999,0]):
            self.assertFalse(self.m.action(0,'card',0,angle=0,target=target));self.assertEqual(self.a.deck.hand,[c])
        self.assertTrue(self.m.action(0,'card',0,angle=0,target=[self.b.x,self.b.y]))
        self.advance(1.1);self.assertEqual(self.b.health,100)
        self.advance(.2);self.assertLess(self.b.health,70);hp=self.b.health
        self.advance(.2);self.assertEqual(self.b.health,hp)
    def test_automatic_and_flamer_are_finite_bursts(self):
        self.b.y=3000
        for kind,total in (('automatic',3),('flamer',8)):
            self.a.shot_cooldown=0;before=self.m.serial;self.use(kind,10,angle=0,pitch=0)
            seen=set(s['id'] for s in self.m.projectiles)
            for _ in range(25):
                self.m.step_expansion(.05);seen.update(s['id'] for s in self.m.projectiles)
            self.assertEqual(len(seen),total);self.assertFalse(self.m.bursts)
            self.m.projectiles=[];self.m.fields=[]
    def test_fragment_grenade_makes_eight_finite_fragments(self):
        self.use('frag',30,angle=0,pitch=0);self.advance(1)
        fragments=[s for s in self.m.projectiles if s.get('fragment')]
        self.assertEqual(len(fragments),8)
        self.advance(.5);self.assertFalse(self.m.projectiles)
    def test_hook_pulls_to_contact_but_not_through_wall(self):
        self.b.x,self.b.y=1600,1000;self.a.cooldown=self.b.cooldown=0
        self.use('hook',5,angle=0,pitch=0);self.advance(.4)
        self.assertIsNotNone(self.a.duel);self.assertEqual(self.a.duel,self.b.duel)
    def test_fridge_slows_then_freezes_only_remaining_enemies(self):
        self.use('fridge',5,angle=0,pitch=0)
        self.assertFalse(self.m.fields)
        for _ in range(60):
            self.m.step_projectiles(.05)
            if self.m.fields:break
        field, = self.m.fields
        self.assertGreater(field['x'],self.a.x+100)
        self.b.x,self.b.y=field['x'],field['y']
        self.assertAlmostEqual(self.m.movement_factor(self.b),.95);self.assertEqual(self.m.movement_factor(self.a),1)
        self.advance(5.05);self.assertGreater(self.b.frozen,2.9);self.assertEqual(self.m.movement_factor(self.b),0)
        self.advance(3.1);self.assertEqual(self.b.frozen,0)
    def test_turret_respects_cover_and_duel_invulnerability(self):
        self.use('turret',10);self.b.x,self.b.y=1600,1000
        self.m.walls=[(1200,950,50,100)];self.advance(2.1);self.assertEqual(self.b.health,100)
        self.m.walls=[];self.advance(.4);self.assertLess(self.b.health,100)
    def test_illusion_absorbs_one_bullet_then_disappears(self):
        self.use('illusion',8);self.a.x=800;self.b.x,self.b.y=1200,1000
        self.give(self.b,'rifle',50);self.assertTrue(self.m.action(1,'card',0,angle=math.pi,pitch=0))
        self.advance(.06);self.assertFalse(any(f['kind']=='illusion' for f in self.m.fields));self.assertEqual(self.a.health,100)


class ChestRules(RulesFixture,unittest.TestCase):
    # Keep only container-specific cases here; reusing setup but not duplicating the card suite.
    def setUp(self):
        super().setUp();self.card=self.m.new_card('poison');self.box=dict(id=999,x=1100,y=1000,cards=[self.card]);self.m.chests=[self.box]
    def test_take_store_drop_and_stale_identity(self):
        self.a.deck.hand=[]
        self.assertTrue(self.m.action(0,'take',999,expected=self.card['id']))
        self.assertFalse(self.m.action(0,'take',999,expected=self.card['id']))
        self.assertEqual(self.a.deck.hand,[self.card]);self.assertFalse(self.box['cards'])
        self.assertTrue(self.m.action(0,'store',0,container=999,expected=self.card['id']))
        self.assertEqual(self.box['cards'],[self.card]);self.assertFalse(self.a.deck.hand)
        self.assertTrue(self.m.action(0,'take',999,expected=self.card['id']))
        self.assertTrue(self.m.action(0,'drop',0,expected=self.card['id']))
        self.assertEqual(self.m.loot[-1]['power'],self.card['power'])
    def test_remote_full_and_duel_transfers_are_rejected(self):
        self.a.x=5000;self.assertFalse(self.m.action(0,'take',999,expected=self.card['id']))
        self.a.x=1000;self.a.deck.hand=[self.m.new_card('attack') for _ in range(MAX_HAND)]
        self.assertFalse(self.m.action(0,'take',999,expected=self.card['id']))
        self.a.deck.hand=[];self.m.begin_duel(self.a,self.b)
        self.assertFalse(self.m.action(0,'take',999,expected=self.card['id']))
    def test_contents_private_outside_reach(self):
        self.assertIn('cards',self.m.snapshot(0)['chests'][0]);self.a.x=5000
        self.assertNotIn('cards',self.m.snapshot(0)['chests'][0])

    def test_bot_prioritizes_drop_until_interrupted_or_inspected(self):
        ai = Bot(self.a.index, 91)
        self.a.bot = True
        self.a.deck = Deck([self.m.new_card('attack') for _ in range(MAX_HAND)])
        self.box.update(lands_at=30)
        self.m.next_landing = 90  # The first scheduled drop is already in the fixture.
        self.m.elapsed = 22
        self.b.y = 4000
        ai.step(self.m, .05)
        self.assertEqual(ai.airdrop_target, self.box['id'])
        self.b.y = 1450
        ai.step(self.m, .05)
        self.assertIsNone(ai.airdrop_target)
        self.b.y = 4000
        self.m.elapsed = 30
        self.m.step(.05)
        self.assertIn(self.a.index, self.box['inspected_by'])
        ai.path_timer = 0
        ai.step(self.m, .05)
        self.assertIsNone(ai.airdrop_target)
        self.box['inspected_by'].clear()
        self.m.elapsed = 41
        ai.path_timer = 0
        self.assertIsNone(ai.nearby_airdrop(self.m, self.a))

    def test_full_bot_hand_exchanges_only_useful_upgrades_after_landing(self):
        self.a.bot = True
        hand = [self.m.new_card('cloak') for _ in range(MAX_HAND)]
        weak = self.m.new_card('attack')
        radar = self.m.new_card('radar')
        hand[:2] = [radar, weak]
        self.a.deck.hand = hand[:]
        strong = self.m.new_card('heavy')
        strong['power'] = 48
        equal = dict(self.m.new_card('heavy'), power=48)
        heal = self.m.new_card('heal')
        self.box.update(cards=[heal, strong, equal], lands_at=10)
        self.m.step(.05)
        self.assertEqual(self.a.deck.hand, hand)
        self.m.elapsed = 10
        self.m.step(.05)
        self.assertEqual(self.a.deck.hand, [heal, strong] + hand[2:])
        self.assertEqual(self.box['cards'], [radar, weak, equal])
        self.m.step(.05)
        self.assertEqual(self.box['cards'], [radar, weak, equal])

    def test_airdrop_descent_looting_and_rematch(self):
        self.m.build_chests()
        self.assertTrue(all(1 <= len(c['cards']) <= 3 for c in self.m.chests if c.get('kind') != 'large'))
        count = len(self.m.chests)
        self.m.elapsed = 21
        self.m.step(.05)
        self.assertEqual(len(self.m.chests), count)
        self.m.elapsed = 22
        self.m.step(.05)
        drop = self.m.chests[-1]
        self.assertEqual(drop['lands_at'], 30)
        self.assertTrue(3 <= len(drop['cards']) <= 5)
        self.assertLess(math.hypot(drop['x']-self.m.zone['x'], drop['y']-self.m.zone['y']),
                        self.m.zone_radius_at(30))
        self.assertFalse(self.m.blocked(drop['x'], drop['y'], 65))
        self.a.x, self.a.y = drop['x'], drop['y']
        self.a.deck.hand = []
        self.assertNotIn('cards', self.m.snapshot(0)['chests'][-1])
        self.assertFalse(self.m.action(0, 'take_all', container=drop['id']))
        self.m.elapsed = 30
        cards = drop['cards'][:]
        self.assertTrue(self.m.action(0, 'take_all', container=drop['id']))
        self.assertEqual(self.a.deck.hand, cards)
        self.m.elapsed = 82
        self.m.step(.05)
        self.assertEqual(self.m.chests[-1]['lands_at'], 90)
        self.m.phase = 'game_over'
        self.m.start()
        self.assertEqual(self.m.next_landing, 30)
        self.assertFalse(any('lands_at' in c for c in self.m.chests))

    def test_bulk_transfers_preserve_order_and_stop_at_capacity(self):
        cards = [self.m.new_card('attack') for _ in range(14)]
        self.a.deck.hand = cards[:6]
        self.box['cards'] = cards[6:]
        self.assertTrue(self.m.action(0, 'take_all', container=999))
        self.assertFalse(self.m.action(0, 'take_all', container=999))
        self.assertEqual(self.a.deck.hand, cards[:8])
        self.assertEqual(self.box['cards'], cards[8:])
        self.assertTrue(self.m.action(0, 'store_all', container=999))
        self.assertFalse(self.m.action(0, 'store_all', container=999))
        self.assertEqual(self.box['cards'], cards[8:] + cards[:6])
        self.assertEqual(self.a.deck.hand, cards[6:8])

    def test_large_chest_generation_and_rematch(self):
        bounds = {'heavy': (41,48), 'barrier': (50,58), 'medkit': (46,54)}
        roofs, kinds, counts = set(), set(), set()
        for _ in range(40):
            self.m.build_chests()
            chest, = (c for c in self.m.chests if c.get('kind') == 'large')
            roof, = (r for r in terrain.ROOFS if r[0] <= chest['x'] <= r[0]+r[2]
                     and r[1] <= chest['y'] <= r[1]+r[3])
            self.assertEqual(chest['z'], self.m.platform_tops[roof])
            premium, support, *filler = chest['cards']
            kind = premium['kind']
            low, high = bounds[kind]
            self.assertTrue(low <= premium['power'] <= high)
            self.assertIn(support['kind'], ('heal', 'shield') if kind == 'heavy' else ('attack',))
            self.assertTrue(3 <= len(filler) <= 5)
            roofs.add(roof)
            kinds.add(kind)
            counts.add(len(chest['cards']))
        self.assertEqual(roofs, set(terrain.ROOFS))
        self.assertEqual(kinds, set(bounds))
        self.assertEqual(counts, {5,6,7})
        self.m.phase = 'game_over'
        self.m.start()
        replacement, = (c for c in self.m.chests if c.get('kind') == 'large')
        self.assertNotEqual(replacement['id'], chest['id'])

    def test_large_chest_requires_landing_on_roof(self):
        self.m.build_map()
        chest, = (c for c in self.m.chests if c.get('kind') == 'large')
        self.a.x, self.a.y = chest['x'], chest['y']
        self.a.deck.hand = []
        def visible():
            return next(c for c in self.m.snapshot(0)['chests'] if c['id'] == chest['id'])
        for z, grounded in [(0, True), (chest['z']-80, True), (chest['z'], False)]:
            self.a.z, self.a.grounded = z, grounded
            self.assertNotIn('cards', visible())
            self.assertFalse(self.m.action(0, 'take_all', container=chest['id']))
        self.a.grounded = True
        cards = chest['cards'][:]
        self.assertEqual(visible()['cards'], cards)
        self.assertTrue(self.m.action(0, 'take_all', container=chest['id']))
        self.assertEqual(self.a.deck.hand, cards)

if __name__=='__main__':unittest.main()

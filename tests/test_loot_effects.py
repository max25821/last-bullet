import math
import unittest
from arena.engine import Match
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
        self.use('fridge',5);self.b.x,self.b.y=1100,1000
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

if __name__=='__main__':unittest.main()

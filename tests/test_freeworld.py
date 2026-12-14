import math
from random import Random
import unittest
from arena.blackjack import Blackjack, score
from arena.freeworld import DEALER,START,FreeWorld,LocalWorldClient,pedestrian_graph
from arena.animals import ANIMAL_MODELS


class BlackjackRules(unittest.TestCase):
    def test_soft_aces_house_draws_and_push(self):
        self.assertEqual(score(['A','A','9']),21)
        self.assertEqual(score(['A','K','9']),20)
        game=Blackjack(Random(42),10)
        game.hand,game.dealer,game.deck=['10','8'],['J','6'],['2']
        game.result=None
        self.assertEqual(game.snapshot()['dealer'],['J',None])
        self.assertFalse(game.play('blackjack_stand',9))
        self.assertTrue(game.play('blackjack_stand',10))
        self.assertEqual(game.result,'push')
        self.assertEqual(game.snapshot()['dealer_score'],18)

    def test_city_uses_a_new_turn_after_draw_and_cannot_shoot_from_table(self):
        city=FreeWorld(1)
        self.assertFalse(city.line_clear(*START,*DEALER))
        self.assertFalse(city.snapshot()['dealer']['near'])
        self.assertFalse(city.action(0,'blackjack_hit',expected=1))
        city.players[0].x,city.players[0].y=DEALER
        self.assertTrue(city.action(0,'interact'))
        game=city.blackjack[0]
        game.hand,game.dealer,game.deck,game.result=['10','3'],['J','7'],['2'],None
        turn=game.turn
        self.assertTrue(city.action(0,'blackjack_hit',expected=turn))
        self.assertFalse(city.action(0,'blackjack_hit',expected=turn))
        self.assertEqual(score(game.hand),15)
        city.armed.add(0)
        self.assertFalse(city.action(0,'city_shoot',angle=0,pitch=0))
        self.assertTrue(city.action(0,'blackjack_close'))


class FreeWorldRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.world=FreeWorld(26)

    def test_pedestrian_paths_never_cross_buildings(self):
        m=self.world;points,edges=pedestrian_graph()
        for node,neighbors in edges.items():
            ax,ay=points[node]
            for end in neighbors:
                bx,by=points[end]
                for i in range(21):
                    self.assertFalse(m.blocked(ax+(bx-ax)*i/20,ay+(by-ay)*i/20,30))

    def test_animal_spawn_varies_by_seed_and_is_away_from_player_and_obstacles(self):
        positions=[]
        for seed in range(8):
            m=FreeWorld(seed);p=m.players[0];party=m.snapshot()['animals']
            positions.append((round(m.animals.x),round(m.animals.y)))
            self.assertGreaterEqual(math.hypot(m.animals.x-p.x,m.animals.y-p.y),900)
            for animal,spec in zip(party,ANIMAL_MODELS):
                self.assertFalse(m.blocked3d(animal['x'],animal['y'],0,spec['radius']))
        self.assertEqual(len(set(positions)),len(positions))
        self.assertEqual(FreeWorld(7).animals.snapshot(),FreeWorld(7).animals.snapshot())

    def test_npcs_walk_and_never_start_combat(self):
        m=FreeWorld(26);before=[(n.x,n.y) for n in m.pedestrians]
        for _ in range(180):m.step(.05)
        self.assertTrue(any(math.hypot(n.x-x,n.y-y)>100 for n,(x,y) in zip(m.pedestrians,before)))
        self.assertFalse(m.duels);self.assertFalse(m.loot);self.assertFalse(m.projectiles)
        self.assertEqual(m.phase,'playing');self.assertEqual(m.players[0].health,100)

    def test_no_zone_or_instant_victory(self):
        m=FreeWorld(1);initial=m.zone['radius'];m.elapsed=600;m.step(.05)
        self.assertEqual(m.zone['radius'],initial);self.assertEqual(m.phase,'playing')
        self.assertEqual(sum(p.alive for p in m.players),1)
        self.assertEqual(m.snapshot()['mode'],'freeworld')

    def test_talking_requires_proximity_and_stops_npc(self):
        m=FreeWorld(1);p=m.players[0];n=m.pedestrians[0]
        self.assertFalse(m.action(0,'talk'))
        p.x,p.y=n.x+100,n.y
        self.assertTrue(m.action(0,'talk'));self.assertIn(n.name,p.notice)
        before=n.x,n.y;m.step(.05)
        self.assertEqual((n.x,n.y),before);self.assertGreater(n.talking,0)
        self.assertIsNone(p.duel)

    def test_local_input_jump_sprint_and_collision(self):
        c=LocalWorldClient('Макс');p=c.world.players[0]
        self.assertEqual(c.snapshot()['players'][0]['name'],'Макс')
        c.input(dx=1,sprint=True);self.assertTrue(c.action('jump'))
        c.step(.05);self.assertGreater(p.z,0);self.assertTrue(p.sprinting)
        self.assertFalse(c.action('card',0));self.assertFalse(c.action('duel'))
        b=c.world.buildings[0]
        p.x,p.y,p.z=b['x']-50,b['y']+b['h']/2,0
        c.world.move(p,500,0);self.assertLess(p.x,b['x'])
        c.close();before=p.x;c.step(.05);self.assertEqual(p.x,before)

    def test_animals_keep_formation_and_complete_route_without_hitting_buildings(self):
        m=FreeWorld(26);group=m.animals
        original=group.snapshot();visited=set();max_travel=0
        for _ in range(6000):
            group.step(.05);visited.add(group.target)
            party=group.snapshot();max_travel=max(max_travel,math.hypot(original[0]['x']-party[0]['x'],original[0]['y']-party[0]['y']))
            self.assertEqual([a['kind'] for a in party],['dog','cat','bear'])
            for animal,spec in zip(party,ANIMAL_MODELS):
                self.assertFalse(m.blocked(animal['x'],animal['y'],spec['radius']))
            distances=[math.hypot(a['x']-b['x'],a['y']-b['y']) for a,b in zip(party,party[1:])]
            self.assertTrue(all(abs(d-150)<.01 for d in distances))
        self.assertIn(len(group.route)-1,visited)
        self.assertGreater(max_travel,100)

    def test_city_projectile_stops_at_building(self):
        city=FreeWorld(1,online=True)
        city.join(0,'Хост');city.join(1,'Гость')
        building=city.buildings[0]
        shooter,guest=city.players[:2]
        shooter.x=building['x']-90
        guest.x=building['x']+building['w']+90
        shooter.y=guest.y=building['y']+100
        city.armed.add(shooter.index)
        self.assertTrue(city.action(shooter.index,'city_shoot',angle=0,pitch=0))
        for _ in range(10):city.step(.05)
        self.assertEqual(guest.health,100)
        self.assertFalse(city.projectiles)

    def test_two_drivers_use_different_cars_and_disconnect_releases_seat(self):
        city=FreeWorld(1,online=True)
        city.join(0,'Хост');city.join(1,'Гость')
        first,second=city.vehicles.cars[:2]
        host,guest=city.players[:2]
        host.x,host.y=guest.x,guest.y=first.x-300,first.y
        self.assertTrue(city.action(0,'interact'))
        self.assertFalse(city.action(1,'interact'))
        guest.x,guest.y=second.x-300,second.y
        self.assertTrue(city.action(1,'interact'))
        self.assertEqual(city.snapshot(0)['driving'],0)
        self.assertEqual(city.snapshot(1)['driving'],1)
        city.input(1,{'throttle':1})
        city.step(.05)
        self.assertGreater(second.speed,0)
        self.assertEqual(first.speed,0)
        city.leave(1)
        self.assertFalse(city.snapshot(0)['vehicles'][1]['occupied'])
        self.assertEqual(second.speed,0)


if __name__=='__main__':unittest.main()

import math
import unittest
from arena import terrain
from arena.engine import BODY_HEIGHT, Bot, Match, SPEED, SPRINT_SPEED, wall_height


class Physics(unittest.TestCase):
    def test_service_tunnel_crossings_and_pursuit(self):
        cases = [
            ((11240,4350),(12680,2360,0)),
            ((12440,2090),(11240,4530,0)),
            ((12440,2090),(12390,2800,-320)),
            ((11240,4300),(11450,3670,-320)),
        ]
        for start,goal in cases:
            with self.subTest(start=start,goal=goal):
                m = Match(3)
                m.configure_population({0},1)
                m.start()
                m.phase,m.elapsed = 'playing',31
                m.loot.clear()
                m.chests.clear()
                target,bot = m.players[:2]
                target.x,target.y,target.z = goal
                bot.x,bot.y = start
                ai = Bot(1,3)
                lowest = 0
                for _ in range(1200):
                    ai.step(m,1/60)
                    m.step(1/60)
                    lowest = min(lowest,bot.z)
                    if bot.duel is not None:
                        break
                self.assertEqual(lowest,terrain.TUNNEL_BOTTOM)
                self.assertIsNotNone(bot.duel)
                self.assertLess(abs(bot.z-target.z),50)

    def test_service_passage_cover_and_dry_ramps(self):
        for l,t,r,b in terrain.SERVICE_TUNNEL.ramps:
            for x in (l,(l+r)/2,r):
                for y in range(t,b+1,20):
                    self.assertFalse(terrain.in_water(x,y))
        x,y = terrain.SERVICE_TUNNEL.path[2]
        self.assertFalse(self.m.ray_clear(x,y,100,x,y,terrain.TUNNEL_BOTTOM+100))
        self.assertEqual(terrain.ground_height(x,y,0),0)
        self.assertEqual(terrain.ground_height(x,y,-320),terrain.TUNNEL_BOTTOM)

    def test_pump_station_window_roof_and_access_from_bridges(self):
        for bridge in terrain.BRIDGES[-2:]:
            m = Match(3)
            m.configure_population({0},1)
            m.start()
            m.phase = 'playing'
            x,y = terrain.center(bridge)
            self.assertEqual(m.ray_clear(12550,2470,150,x,y,145),bridge == terrain.BRIDGES[-1])
            self.assertFalse(m.ray_clear(12550,2470,150,12550,2470,450))
            self.assertTrue(m.ray_clear(12550,2470,150,12610,2470,150))
            box, = (c for c in m.chests if (c['x'],c['y']) == terrain.STATION_CHEST)
            self.assertTrue(1 <= len(box['cards']) <= 3)
            m.chests = [box]
            m.loot.clear()
            runner = m.players[1]
            runner.x,runner.y = x,bridge[1]+20
            m.players[0].x,m.players[0].y = 4000,4000
            ai = Bot(1,3)
            for _ in range(900):
                ai.step(m,1/60)
                m.step(1/60)
                if not box['cards']:
                    break
            self.assertFalse(box['cards'])
            self.assertTrue(terrain.at_station(runner.x,runner.y))

    def test_bank_ramps_are_dry_and_bend_blocks_line_of_sight(self):
        for (x,y),direction in zip(terrain.PORTALS,(1,-1)):
            for dx in (-terrain.TUNNEL_HALF_WIDTH,0,terrain.TUNNEL_HALF_WIDTH):
                for step in range(0,terrain.RAMP_LENGTH+1,20):
                    self.assertFalse(terrain.in_water(x+dx,y+direction*step))
        a,b = terrain.PASSAGE[1],terrain.PASSAGE[-2]
        z = terrain.TUNNEL_BOTTOM+100
        self.assertFalse(self.m.ray_clear(*a,z,*b,z))

    def test_pursuit_from_surface_to_tunnel_and_loot_pocket(self):
        for x,y in ((terrain.TUNNEL_X,5300),(terrain.WEST_TUNNEL.center_x(5900),5900),
                    (terrain.POCKET_END-65,terrain.POCKET_Y)):
            with self.subTest(x=x,y=y):
                m = Match(3)
                m.configure_population({0},1)
                m.start()
                m.phase = 'playing'
                target, bot = m.players[:2]
                target.x, target.y, target.z = x, y, terrain.TUNNEL_BOTTOM
                bot.x, bot.y = x, y
                ai = Bot(bot.index,3)
                used_ramp = False
                for _ in range(1200):
                    ai.step(m,1/60)
                    m.step(1/60)
                    used_ramp |= terrain.TUNNEL_BOTTOM < bot.z < 0
                    if bot.duel is not None:
                        break
                self.assertTrue(used_ramp)
                self.assertEqual(bot.z,terrain.TUNNEL_BOTTOM)
                self.assertIsNotNone(bot.duel)
                self.assertEqual(bot.duel,target.duel)

    def test_zone_damages_surface_and_tunnel_equally(self):
        m = Match(3)
        m.configure_population({0,1},0)
        m.start()
        m.phase, m.elapsed = 'playing', 270
        below, above = m.players[:2]
        below.x = above.x = terrain.TUNNEL_X
        below.y = above.y = 5250
        below.z = terrain.TUNNEL_BOTTOM
        for _ in range(300):
            m.step(.05)
            self.assertEqual(below.health,above.health)
            if not below.alive:
                break
        self.assertFalse(below.alive)

    def test_loot_pocket_access_and_return_to_corridor(self):
        m = Match(9)
        m.configure_population({0},0)
        m.start()
        m.phase = 'playing'
        chest, = (c for c in m.chests if c.get('z') == terrain.TUNNEL_BOTTOM)
        player = m.players[0]
        player.x,player.y = chest['x'],chest['y']
        player.deck.hand.clear()
        self.assertNotIn('cards', next(c for c in m.snapshot(0)['chests'] if c['id']==chest['id']))
        self.assertFalse(m.action(0,'take_all',container=chest['id']))
        player.x,player.z = terrain.TUNNEL_X,terrain.TUNNEL_BOTTOM
        m.move(player, chest['x']-player.x, 0)
        self.assertAlmostEqual(player.x,chest['x'])
        self.assertEqual(player.z,terrain.TUNNEL_BOTTOM)
        cards = chest['cards'][:]
        self.assertTrue(1 <= len(cards) <= 3)
        self.assertTrue(m.action(0,'take_all',container=chest['id']))
        self.assertEqual(player.deck.hand,cards)
        m.move(player,0,500)
        self.assertLess(player.y,terrain.POCKET_SOUTH)
        m.move(player,terrain.TUNNEL_X-player.x,0)
        self.assertAlmostEqual(player.x,terrain.TUNNEL_X)

    def test_bot_traverses_river_tunnel_in_both_directions(self):
        for direction in (1, -1):
            m = Match(3)
            m.configure_population({0}, 1)
            m.start()
            m.phase, m.elapsed = 'playing', 30
            m.loot.clear()
            m.chests.clear()
            start, end = terrain.PORTALS[::direction]
            target, runner = m.players[:2]
            runner.x, runner.y = start[0], start[1]-160*direction
            target.x, target.y = end[0], end[1]+480*direction
            ai = Bot(runner.index, 3)
            lowest = 0
            for _ in range(900):
                ai.step(m, 1/60)
                m.step(1/60)
                lowest = min(lowest, runner.z)
                if (runner.y-end[1])*direction > 40 and runner.z == 0:
                    break
            else:
                self.fail('Bot did not leave through the opposite ramp')
            self.assertEqual(lowest, terrain.TUNNEL_BOTTOM)

    def test_bridge_separates_combat_and_jump_from_tunnel(self):
        m = Match(3)
        m.configure_population({0, 1}, 0)
        m.start()
        m.phase = 'playing'
        below, above = m.players[:2]
        below.x = above.x = terrain.TUNNEL_X
        below.y = above.y = 5250
        below.z = terrain.TUNNEL_BOTTOM
        below.cooldown = above.cooldown = 0
        self.assertFalse(m.ray_clear(below.x,below.y,below.z+100,above.x,above.y,100))
        m.shoot(above,'rifle',0,-math.pi/2,50)
        m.shoot(below,'rifle',0,math.pi/2,50)
        self.assertTrue(m.action(0,'jump'))
        for _ in range(60):
            m.step(1/60)
            self.assertLessEqual(below.z+BODY_HEIGHT, terrain.TUNNEL_CEILING)
        self.assertEqual((below.health,above.health),(100,100))
        self.assertIsNone(below.duel)
        self.assertEqual(below.z,terrain.TUNNEL_BOTTOM)
        above.z = terrain.TUNNEL_BOTTOM
        m.step(1/60)
        self.assertIsNotNone(below.duel)

    def setUp(self):
        self.m=Match(17);self.m.start();self.m.phase='playing'
        self.m.walls=[];self.m.loot=[];self.m.loot_timer=100
        self.p=self.m.players[0];self.p.x,self.p.y=900,700

    def advance(self,seconds):
        for _ in range(round(seconds*60)):self.m.step(1/60)

    def test_jump_no_double_jump_and_lands(self):
        self.assertTrue(self.m.action(0,'jump'));self.assertFalse(self.m.action(0,'jump'))
        maximum=0
        for _ in range(90):
            self.m.step(1/60);maximum=max(maximum,self.p.z)
        self.assertGreater(maximum,140);self.assertLess(maximum,160)
        self.assertEqual(self.p.z,0);self.assertTrue(self.p.grounded)

    def test_tall_cover_blocks_walking_and_jumping(self):
        self.m.walls=[(1000,600,120,200)]
        self.m.move(self.p,200,0);self.assertLess(self.p.x,1000)
        self.m.action(0,'jump');self.advance(.25);self.m.move(self.p,250,0)
        self.assertLess(self.p.x,1000)

    def test_landing_on_tall_cover_and_falling_off(self):
        self.m.walls=[(800,600,200,200)]
        self.p.z,self.p.vz,self.p.grounded=wall_height(0)+20,-100,False
        self.advance(.4);self.assertEqual(self.p.z,wall_height(0))
        self.m.move(self.p,400,0);self.advance(.8)
        self.assertEqual(self.p.z,0)

    def test_parkour_route_and_loot_on_upper_deck(self):
        m = Match(5)
        m.configure_population({0}, 0)
        m.start()
        m.phase = 'playing'
        player = m.players[0]
        course = m.courses[0]
        player.x, player.y = terrain.entrance(course)
        m.input(0, dict(dy=1))
        for i, rect in enumerate(course):
            self.assertTrue(m.action(0, 'jump'))
            for _ in range(90):
                m.step(1/60)
                if player.grounded:
                    break
            self.assertEqual(player.z, (i+1)*80)
            if i+1 < len(course):
                for _ in range(60):
                    if player.y >= rect[1]+rect[3]-40:
                        break
                    m.step(1/60)
        m.input(0, {})
        self.assertTrue(m.action(0, 'drop', 0))
        card = m.loot[-1]
        self.assertEqual(card['z'], 320)
        for _ in range(100):
            m.step(1/60)
        self.assertIn(card['id'], [c['id'] for c in player.deck.hand])

    def test_bot_can_reach_opponent_on_highest_deck(self):
        for course in terrain.COURSES:
            with self.subTest(roof=course[-1]):
                m = Match(5)
                m.configure_population({0}, 1)
                m.start()
                m.phase, m.elapsed, m.next_landing = 'playing', 35, 1000
                player, bot = m.players[:2]
                player.x, player.y = terrain.center(course[-1])
                player.z = m.platform_tops[course[-1]]
                bot.x, bot.y = terrain.entrance(course)
                bot.deck.hand = [m.new_card('attack') for _ in range(5)]
                ai = Bot(1,5)
                for _ in range(720):
                    ai.step(m,1/60)
                    m.step(1/60)
                    if bot.duel is not None:
                        break
                self.assertIsNotNone(bot.duel)
                self.assertEqual(bot.duel, player.duel)

    def test_bot_surveys_empty_deck_and_leaves(self):
        m = Match(52)
        m.configure_population({0}, 1)
        m.start()
        m.phase = 'playing'
        m.loot.clear()
        m.chests.clear()
        player, bot = m.players[:2]
        player.x, player.y = m.width-1200, m.height-1000
        bot.x, bot.y = terrain.entrance(m.courses[0])
        bot.deck.hand = [m.new_card('attack') for _ in range(5)]
        ai = Bot(1,52)
        headings = set()
        for _ in range(600):
            ai.step(m,1/60)
            if ai.scan_started is not None and m.elapsed-ai.scan_started < 2:
                self.assertEqual(bot.z, m.platform_tops[m.courses[0][-1]])
                self.assertTrue(bot.grounded)
                self.assertEqual((bot.controls['dx'], bot.controls['dy']), (0,0))
                headings.add(round(bot.controls['angle'],1))
            m.step(1/60)
        self.assertGreater(len(headings), 50)
        self.assertEqual(bot.z, 0)
        self.assertIsNone(ai.lookout)
        self.assertGreater(ai.next_lookout, m.elapsed)
        ai.reset_navigation()
        self.assertEqual(ai.next_lookout, 0)

    def test_sprint_faster_and_spends_stamina(self):
        self.m.input(0,dict(dx=1,sprint=True));x=self.p.x;self.advance(1)
        self.assertAlmostEqual(self.p.x-x,SPRINT_SPEED,delta=.1)
        self.assertLess(self.p.stamina,100)
        self.m.input(0,dict(dx=1));x=self.p.x;self.advance(1)
        self.assertAlmostEqual(self.p.x-x,SPEED,delta=.1)

    def test_wading_and_bridge_speed(self):
        x = 1700
        self.m.input(0,dict(dy=1))
        for y, factor in ((5240,1), (6000,.32)):
            self.p.x,self.p.y = x,y
            self.advance(.2)
            self.assertAlmostEqual(self.p.y-y,.2*SPEED*factor)


if __name__=='__main__':unittest.main()

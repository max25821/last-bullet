import importlib.util
import math
import os
import time
import unittest

AVAILABLE=bool(importlib.util.find_spec('panda3d') and importlib.util.find_spec('pygame'))
if AVAILABLE:
    os.environ['SDL_AUDIODRIVER']='dummy'
    from panda3d.core import Point3
    from arena.shooter3d import Shooter3D
    from arena.world3d import position
    from arena.network import Client,GameServer
    from arena.cards import Deck

    class FixtureServer(GameServer):
        def _message(self,peer,message):
            if message.get('type')!='fixture':return super()._message(peer,message)
            m=self.match;m.phase='waiting';m.start();m.phase='playing';m.walls=[];m.loot=[];m.loot_timer=100
            m.result='fixture:'+str(message['generation'])
            for i,p in enumerate(m.players):
                p.bot=False;p.x,p.y=4700+i*70,4200
            a,b=m.players[:2]
            a.x,a.y,b.x,b.y=4800,3600,4872,2900
            cards=[m.new_card(k) for k in ('rifle','medkit','shield')]
            cards[0]['power']=42
            a.deck=Deck(cards)
            if message.get('duel'):
                a.cooldown=b.cooldown=0;b.x,b.y=4840,3600
                m.step(.01);m.duels[a.duel].turn=0


@unittest.skipUnless(AVAILABLE,'Install requirements.txt for OpenGL TPS tests')
class TPSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=Shooter3D(offscreen=True,size=(960,540))
        cls.server=FixtureServer(host='127.0.0.1',port=0,seed=42).start()
        cls.client=Client('127.0.0.1',cls.server.port,'TPS')
        cls.app.hud.server=cls.server;cls.app.hud.client=cls.client;cls.app.hud.page='game'
        cls.generation=0

    @classmethod
    def tearDownClass(cls):
        cls.app.close()
        assert not cls.server.error,cls.server.error

    def pump(self,predicate,timeout=4):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.app.taskMgr.step()
            self.assertFalse(self.client.error,self.client.error)
            if predicate():return
        self.fail('TPS network condition timed out')

    def fixture(self,duel=False):
        type(self).generation+=1;n=type(self).generation
        self.client.messages.put(dict(type='fixture',generation=n,duel=duel))
        self.pump(lambda:self.app.hud.state and self.app.hud.state['result']=='fixture:'+str(n))
        self.app.hud.positions.clear();self.app.hud.heights.clear();self.app.camera_target=None
        self.app.taskMgr.step()

    def setUp(self):
        self.app.keys.clear();self.app.yaw,self.app.pitch,self.app.distance=0,8,3.6
        self.app.fire_held=self.app.ads=self.app.inventory=False
        self.app.hud.aiming=None;self.app.hud.paused=False
        self.fixture()

    def test_full_viewport_and_shoulder_camera(self):
        self.assertEqual(self.app.display_region.getLeft(),0)
        self.assertEqual(self.app.display_region.getRight(),1)
        camera=self.app.camera.getPos()
        self.assertGreater(camera.x,.4)
        self.assertLess(camera.z,2.2)
        self.assertLess((camera-Point3(0,0,1.42)).length(),4)

    def test_new_connection_reusing_a_chest_id_builds_the_rooftop_model(self):
        world = self.app.world
        chest = dict(id=19, x=400, y=3500, count=2)
        state = dict(self.app.hud.state, chests=[chest])
        world.update_expansion(state)
        small = world.chests[19]['root']
        self.app.hud.connection_token += 1
        chest.update(kind='large', z=320, count=6)
        world.update_expansion(state)
        large = world.chests[19]['root']
        self.assertTrue(small.isEmpty())
        self.assertAlmostEqual(large.getSx(), 2)
        self.assertAlmostEqual(large.getZ(), 3.2, places=5)
        chest['count'] = 0
        world.update_expansion(state)
        self.assertEqual(world.chests[19]['root'], large)
        self.assertLess(world.chests[19]['lid'].getP(), 0)

    def test_ground_card_refreshes_when_id_reused(self):
        world = self.app.world
        item = dict(id=99999,kind='attack',power=20,x=4800,y=3600)
        state = dict(self.app.hud.state,loot=[item])
        world.update(state,0)
        original = world.loot[item['id']][0]
        item.update(kind='heal',power=25)
        world.update(state,0)
        refreshed = world.loot[item['id']][0]
        self.assertTrue(original.isEmpty())
        self.assertEqual(refreshed.getPythonTag('card-value'),('heal',25))
        world.update(state,0)
        self.assertEqual(world.loot[item['id']][0],refreshed)
        self.app.hud.connection_token += 1
        world.update(state,0)
        self.assertTrue(refreshed.isEmpty())
        self.assertEqual(world.loot[item['id']][0].getPythonTag('card-value'),('heal',25))

    def test_mouse_look_changes_yaw_and_limits_pitch(self):
        self.app.look_delta(100,100)
        self.assertAlmostEqual(self.app.yaw,347)
        self.assertAlmostEqual(self.app.pitch,20)
        self.app.look_delta(0,10000)
        self.assertEqual(self.app.pitch,65)
        self.app.look_delta(0,-10000)
        self.assertEqual(self.app.pitch,-48)

    def test_movement_is_relative_to_view_and_normalized(self):
        self.app.yaw=90;self.app.keys={'w','d'}
        dx,dy=self.app.movement()
        self.assertAlmostEqual(math.hypot(dx,dy),1)
        self.assertLess(dx,0)

    def test_jump_and_sprint_reach_server(self):
        self.app.key_down('shift');self.app.key_down('w');self.app.key_down('space')
        self.pump(lambda:self.app.hud.state['players'][0]['z']>20)
        player=self.app.hud.state['players'][0]
        self.assertTrue(player['sprinting'])
        self.assertLess(player['stamina'],100)
        self.app.key_up('shift');self.app.key_up('w')

    def test_unarmed_click_does_not_shoot(self):
        self.app.left_click()
        for _ in range(8):self.app.taskMgr.step()
        self.assertFalse(self.app.hud.state['projectiles'])
        self.assertEqual(len(self.app.hud.state['players'][0]['hand']),3)
        self.assertTrue(self.app.world.actors[0]['weapon'].isHidden())
        self.app.left_up()
        self.assertFalse(self.app.fire_held)

    def test_3d_card_aim_hits_target(self):
        self.app.camera.lookAt(Point3(*position(4872,2900,.85)))
        self.app.hud.choose_card(0)
        self.app.hud.shoot_at((720,450))
        self.pump(lambda:self.app.hud.state['players'][1]['health']==58)
        self.assertEqual([c['kind'] for c in self.app.hud.state['players'][0]['hand']],['medkit','shield'])

    def test_menu_and_lobby_bot_controls(self):
        hud=self.app.hud
        old=hud.bot_count
        hud.trigger('menu_bots_minus')
        self.assertEqual(hud.bot_count,old-1)
        hud.trigger('menu_bots_plus')
        self.assertEqual(hud.bot_count,old)
        hud.page='menu';hud.draw()
        hud.buttons=[];hud.lobby()
        self.assertTrue(any(action=='room_bots_minus' for _,action in hud.buttons))
        hud.page='game'

    def test_escape_releases_mouse_and_stops_firing(self):
        self.app.left_click();self.app.key_down('escape')
        self.app.taskMgr.step()
        self.assertTrue(self.app.hud.paused)
        self.assertFalse(self.app.mouse_locked)
        self.assertFalse(self.app.fire_held)

    def test_duel_flee_still_works(self):
        self.fixture(duel=True);self.app.key_down('f')
        self.pump(lambda:self.app.hud.state['players'][0]['duel'] is None)
        self.assertEqual(self.app.hud.state['players'][0]['health'],80)


if __name__=='__main__':unittest.main()

import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

AVAILABLE=bool(importlib.util.find_spec('panda3d') and importlib.util.find_spec('pygame'))
if AVAILABLE:
    os.environ['SDL_AUDIODRIVER']='dummy'
    from arena.shooter3d import Shooter3D
    from arena.assets3d import AssetLibrary
    from model_fixture import gltf,glb
    import pygame as pg


@unittest.skipUnless(AVAILABLE,'Install requirements.txt for 3D city tests')
class City3DTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=Shooter3D(offscreen=True,size=(960,600))
    @classmethod
    def tearDownClass(cls):cls.app.close()

    def setUp(self):self.app.start_freeworld()

    def pump(self,frames=8):
        for _ in range(frames):self.app.taskMgr.step()

    def test_menu_button_and_peaceful_world_render(self):
        hud=self.app.hud;hud.page='menu';hud.draw()
        self.assertTrue(any(action=='freeworld' for _,action in hud.buttons))
        hud.page='game';self.pump()
        self.assertEqual(len(self.app.city.people),26)
        self.assertTrue(self.app.world.root.isHidden())
        self.assertFalse(self.app.city.root.isHidden())
        self.assertEqual(len(self.app.colliders),len(hud.state['buildings']))
        self.assertFalse(hud.card_rects)

    def test_talk_and_jump_controls_work_without_network(self):
        m=self.app.hud.client.world;n=m.pedestrians[0];p=m.players[0]
        p.x,p.y=n.x+100,n.y;self.pump()
        self.app.key_down('e');self.assertIn(n.name,p.notice)
        self.assertIsNone(p.duel)
        self.app.key_down('space');self.pump(3);self.assertGreater(p.z,0)
        self.app.keys.clear()
        self.assertIsNone(self.app.hud.server)
        self.app.left_click();self.assertFalse(m.projectiles)

    def test_pause_and_menu_release_pointer_and_hide_city(self):
        self.pump();self.app.key_down('escape');self.pump()
        self.assertTrue(self.app.hud.paused);self.assertFalse(self.app.mouse_locked)
        self.app.hud.trigger('menu');self.pump()
        self.assertEqual(self.app.hud.page,'menu')
        self.assertTrue(self.app.city.root.isHidden())

    def test_pistol_follows_right_hand_and_holding_fire_continues_until_release(self):
        app=self.app
        world=app.hud.client.world
        world.armed.add(0)
        self.pump()
        person=app.city.people['player',0]
        pistol=person['pistol']
        hand=pistol.rig.hand if pistol.rig else person['hand']
        self.assertEqual(pistol.node.getParent(),hand)
        lowered=pistol.node.getPos(person['root']).z

        app.left_click()
        self.assertTrue(app.fire_held)
        app.send_controls()
        for _ in range(10):world.step(.05)
        self.assertEqual(sum(event['kind']=='shot' for event in world.events),2)
        app.city.update(world.snapshot(),.02)
        self.assertFalse(pistol.flash.isHidden())
        self.assertGreater(pistol.node.getPos(person['root']).z,lowered+.15)

        app.left_up()
        app.send_controls()
        for _ in range(12):world.step(.05)
        self.assertEqual(sum(event['kind']=='shot' for event in world.events),2)

    def test_model_importers_materials_size_and_skeletal_animation(self):
        with tempfile.TemporaryDirectory() as t:
            folder=Path(t)
            glb(folder/'body.glb');gltf(folder/'rig.gltf',True)
            (folder/'house.obj').write_text('mtllib house.mtl\nv -1 0 0\nv 1 0 0\nv 0 0 2\nvt 0 0\nvt 1 0\nvt 0.5 1\nusemtl wall\nf 1/1 2/2 3/3\n')
            (folder/'house.mtl').write_text('newmtl wall\nKd 0.8 0.3 0.2\nmap_Kd wall.png\n')
            surface=pg.Surface((2,2));surface.fill((200,80,50));pg.image.save(surface,folder/'wall.png')
            (folder/'models.json').write_text(json.dumps(dict(player=dict(path='body.glb'),
                npcs=[dict(path='rig.gltf',animations=dict(walk='Walk'))],buildings=[dict(path='house.obj')])))
            library=AssetLibrary(self.app.loader,folder)
            for role in ('player','npcs','buildings'):
                model=library.load(self.app.render,role)
                self.assertIsNotNone(model,library.errors)
                low,high=model.root.getTightBounds()
                self.assertAlmostEqual(high.z-low.z,1.75,places=3)
                self.assertAlmostEqual(low.z,0,places=3)
                if role=='npcs':
                    model.animate(True);self.assertEqual(model.playing,'Walk')
                    self.assertIn('Walk',model.actor.getAnimNames())
                if role=='buildings':self.assertGreater(len(model.root.findAllTextures()),0)
                model.cleanup()
            self.assertFalse(library.errors)

    def test_broken_assets_fall_back_without_crashing(self):
        with tempfile.TemporaryDirectory() as t:
            folder=Path(t);(folder/'models.json').write_text('{broken')
            library=AssetLibrary(self.app.loader,folder)
            self.assertIsNone(library.load(self.app.render,'player'))
            self.assertTrue(library.errors)
            library.config={'player':{'path':'missing.glb'}}
            self.assertIsNone(library.load(self.app.render,'player'))

    def test_downloaded_animals_render_animate_and_stay_on_ground(self):
        self.pump()
        city=self.app.city
        self.assertEqual(len(city.animals),3)
        expected={0:'Take 001',1:'WalkCycle',2:'GltfAnimation 0'}
        before=self.app.hud.state['animals']
        frames={i:m.actor.getCurrentFrame() for i,m in city.animals.items()}
        for _ in range(20):self.app.taskMgr.step()
        for index,model in city.animals.items():
            self.assertIsNotNone(model)
            self.assertEqual(model.playing,expected[index])
            self.assertFalse(model.root.isHidden())
            self.assertNotEqual(model.actor.getCurrentFrame(),frames[index])
            low,high=model.root.getTightBounds(model.root)
            self.assertAlmostEqual(low.z,0,delta=.08)
            self.assertGreater(high.z,.2)
        after=self.app.hud.state['animals']
        self.assertGreater(math.hypot(after[0]['x']-before[0]['x'],after[0]['y']-before[0]['y']),5)
        self.assertFalse(city.assets.errors)

    def test_steering_controls_and_bear_fire_respawn_restore_walking_model(self):
        self.pump()
        app=self.app;m=app.hud.client.world
        app.key_down('e');self.assertEqual(m.vehicles.driving,0)
        car=m.vehicles.cars[0];before=car.y
        app.key_down('w');self.pump(8);app.key_up('w');app.key_down('space')
        self.assertLess(car.y,before)
        target=m.vehicles.cars[1]
        m.vehicles.bear_phase='chasing';m.vehicles.bear_car=target.index
        m.vehicles.bear_x,m.vehicles.bear_y=target.point(190,-35)
        self.pump()
        self.assertEqual(m.vehicles.bear_phase,'burning')
        vehicle=app.city.vehicles.cars[target.index];bear=app.city.animals[2]
        self.assertEqual(bear.root.getParent(),vehicle['root'])
        self.assertFalse(bear.root.isHidden());self.assertFalse(vehicle['fire'].isHidden())
        self.assertLessEqual(m.vehicles.burn_remaining,20)
        m.vehicles.burn_remaining=.001;self.pump()
        self.assertEqual(m.vehicles.bear_phase,'respawning')
        self.assertTrue(bear.root.isHidden());self.assertTrue(vehicle['fire'].isHidden())
        m.vehicles.respawn_remaining=.001;self.pump()
        self.assertEqual(m.vehicles.bear_phase,'walking')
        self.assertEqual(bear.root.getParent(),app.city.root)
        self.assertFalse(bear.root.isHidden());self.assertAlmostEqual(bear.root.getScale().x,1)
        self.assertAlmostEqual(bear.root.getP(),0,delta=.01)
        self.assertEqual(bear.playing,'GltfAnimation 0')
        app.keys.clear()


if __name__=='__main__':unittest.main()

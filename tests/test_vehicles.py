import math
import unittest
from arena.freeworld import FreeWorld
from arena.vehicles import BURN_SECONDS,RESPAWN_SECONDS,WALK_SECONDS,BEAR_TRIGGER_DISTANCE


class VehicleTests(unittest.TestCase):
    def setUp(self):self.m=FreeWorld(26);self.v=self.m.vehicles;self.p=self.m.players[0]
    def advance(self,seconds):
        for _ in range(round(seconds/.05)):self.m.step(.05)
    def enter(self):
        self.assertTrue(self.m.action(0,'interact'));self.assertEqual(self.v.driving,0)
        return self.v.cars[0]
    def board_bear(self):
        car=self.v.cars[0]
        self.v.bear_phase='chasing';self.v.bear_car=car.index
        self.v.bear_x,self.v.bear_y=car.point(190,-35)
        self.m.step(.05)
        self.assertEqual(self.v.bear_phase,'burning');return car

    def near_car(self,index=1):
        c=self.v.cars[index];g=self.m.animals;g.x,g.y,g.angle=c.x+330,c.y-150,0;g.speed=0

    def test_bear_ignores_cars_outside_detection_radius(self):
        self.m.animals.x,self.m.animals.y,self.m.animals.angle=2400,1800,0
        self.v.walk_remaining=0;self.v.step_bear(.01);self.assertEqual(self.v.bear_phase,'walking')
        self.near_car();self.v.step_bear(.01);self.assertEqual(self.v.bear_phase,'chasing')
        self.assertEqual(BEAR_TRIGGER_DISTANCE,450)

    def test_steal_drive_brake_and_exit(self):
        car=self.enter();self.assertTrue(car.stolen);before=car.y
        self.assertFalse(self.m.action(0,'jump'))
        self.m.input(0,dict(throttle=1));self.advance(1)
        self.assertLess(car.y,before-100);self.assertGreater(car.speed,180)
        self.assertFalse(self.m.action(0,'interact'))
        self.m.input(0,dict(brake=True));self.advance(1)
        self.assertEqual(car.speed,0);self.assertTrue(self.m.action(0,'interact'))
        self.assertIsNone(self.v.driving)
        self.assertFalse(self.m.blocked3d(self.p.x,self.p.y,0))
        self.assertFalse(car.contains(self.p.x,self.p.y))

    def test_reverse_and_steer_are_independent_of_camera(self):
        car=self.enter();angle=car.angle;y=car.y
        self.m.input(0,dict(throttle=-1,steer=1));self.advance(.5)
        self.assertLess(car.speed,0);self.assertGreater(car.y,y)
        difference=(car.angle-angle+math.pi)%math.tau-math.pi
        self.assertLess(difference,0)

    def test_high_speed_car_cannot_tunnel_through_wall(self):
        car=self.enter();self.m.walls.append((4300,3100,500,100))
        self.m.input(0,dict(throttle=1));self.advance(3)
        self.assertEqual(car.speed,0)
        self.assertFalse(self.v.blocked(car,car.x,car.y,car.angle))
        self.assertGreater(car.y,3200)

    def test_walking_and_jumping_cannot_enter_parked_car_geometry(self):
        car=self.v.cars[0];self.p.x,self.p.y=4200,3700
        self.m.move(self.p,500,0);self.assertLess(self.p.x,car.x-128)
        self.m.action(0,'jump');self.advance(.2);self.m.move(self.p,500,0)
        self.assertLess(self.p.x,car.x-128)

    def test_bear_autonomously_selects_nearest_unoccupied_car(self):
        self.v.driving=0;self.near_car()
        bear=self.m.animals.snapshot()[2]
        expected=min(self.v.cars[1:],key=lambda c:math.hypot(c.x-bear['x'],c.y-bear['y']))
        self.v.walk_remaining=0;self.v.step_bear(.01)
        self.assertEqual(self.v.bear_phase,'chasing')
        self.assertEqual(self.v.bear_car,expected.index)
        self.assertNotEqual(self.v.bear_car,self.v.driving)

    def test_bear_reselects_car_if_player_takes_his_target(self):
        self.near_car();self.v.walk_remaining=0;self.v.step_bear(.01)
        chosen=self.v.bear_car;self.v.driving=chosen
        self.v.step_bear(.01)
        self.assertNotEqual(self.v.bear_car,chosen)

    def test_bear_waits_when_no_free_car_exists(self):
        self.v.cars=self.v.cars[:1];self.v.driving=0;self.v.walk_remaining=0
        self.v.step_bear(.05)
        self.assertEqual(self.v.bear_phase,'walking');self.assertIsNone(self.v.bear_car)

    def test_bear_navigates_around_buildings_to_reach_a_free_car(self):
        self.near_car();self.v.walk_remaining=0
        for _ in range(2400):
            self.m.step(.05)
            if self.v.bear_phase=='chasing':
                self.assertFalse(self.m.blocked(self.v.bear_x,self.v.bear_y,55))
            if self.v.bear_phase=='burning':break
        self.assertEqual(self.v.bear_phase,'burning')
        self.assertIsNone(self.v.driving)

    def test_twenty_second_fire_then_twenty_second_respawn_near_current_friends(self):
        car=self.board_bear();self.assertEqual(self.v.burn_remaining,BURN_SECONDS)
        original=self.m.animals.snapshot()[2]
        self.advance(19.95)
        self.assertEqual(self.v.bear_phase,'burning');self.assertAlmostEqual(self.v.burn_remaining,.05)
        self.m.step(.05)
        self.assertEqual(self.v.bear_phase,'respawning');self.assertEqual(self.v.respawn_remaining,RESPAWN_SECONDS)
        self.assertTrue(car.scorched);self.assertEqual(len(self.m.snapshot()['animals']),2)
        self.advance(19.95);self.assertEqual(self.v.bear_phase,'respawning')
        self.m.step(.05);self.assertEqual(self.v.bear_phase,'walking')
        party=self.m.snapshot()['animals'];self.assertEqual(len(party),3)
        bear=party[2]
        self.assertTrue(all(math.hypot(bear['x']-f['x'],bear['y']-f['y'])<650 for f in party[:2]))
        self.assertGreater(math.hypot(bear['x']-original['x'],bear['y']-original['y']),100)
        self.assertFalse(self.m.blocked3d(bear['x'],bear['y'],0,55))
        self.assertEqual(self.p.health,100)

    def test_bear_cycle_can_repeat_after_respawn(self):
        self.board_bear();self.advance(40)
        self.assertEqual(self.v.bear_phase,'walking');self.near_car()
        for _ in range(3000):
            self.m.step(.05)
            if self.v.bear_phase=='burning':break
        self.assertEqual(self.v.bear_phase,'burning')

    def test_respawn_uses_safe_nearby_spot_when_formation_slot_is_blocked_by_car(self):
        self.board_bear();self.advance(20)
        desired=self.m.animals.snapshot()[2]
        car=self.v.cars[1];car.x,car.y=desired['x'],desired['y']
        self.v.respawn_remaining=.05;self.m.step(.05)
        self.assertEqual(self.v.bear_phase,'walking')
        party=self.m.snapshot()['animals'];bear=party[2]
        self.assertFalse(self.m.blocked3d(bear['x'],bear['y'],0,55))
        self.assertTrue(all(math.dist((bear['x'],bear['y']),(f['x'],f['y']))<650 for f in party[:2]))

    def test_seated_bear_follows_the_car_and_is_not_in_walking_group(self):
        car=self.board_bear();self.v.driving=car.index;before=self.m.snapshot()['animals'][2]
        self.m.input(0,dict(throttle=1));self.advance(.5)
        bear=self.m.snapshot()['animals'][2];x,y=car.point(62,-35)
        self.assertEqual(bear['pose'],'seated');self.assertTrue(bear['burning'])
        self.assertAlmostEqual(bear['x'],x);self.assertAlmostEqual(bear['y'],y)
        self.assertGreater(math.hypot(bear['x']-before['x'],bear['y']-before['y']),50)
        self.assertEqual(bear['vehicle'],car.index)

    def test_burning_passenger_stays_in_original_car_after_player_changes_cars(self):
        self.board_bear();self.v.driving=1;self.v.cars[1].speed=100
        self.m.step(.05);cars=self.m.snapshot()['vehicles']
        self.assertGreater(cars[0]['burn_remaining'],0);self.assertEqual(cars[1]['burn_remaining'],0)
        self.assertEqual(self.m.snapshot()['animals'][2]['vehicle'],0)

    def test_invalid_controls_cannot_set_speed_or_trigger_fire(self):
        car=self.enter()
        self.m.input(0,dict(throttle=float('nan'),steer=float('inf'),speed=999999,burn_remaining=0))
        self.m.step(.05)
        self.assertEqual(car.speed,0);self.assertTrue(math.isfinite(car.angle))
        self.assertEqual(self.v.bear_phase,'walking')


if __name__=='__main__':unittest.main()

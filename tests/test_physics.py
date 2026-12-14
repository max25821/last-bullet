import unittest
from arena.engine import Match, SPEED, SPRINT_SPEED, wall_height


class Physics(unittest.TestCase):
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

    def test_sprint_faster_and_spends_stamina(self):
        self.m.input(0,dict(dx=1,sprint=True));x=self.p.x;self.advance(1)
        self.assertAlmostEqual(self.p.x-x,SPRINT_SPEED,delta=.1)
        self.assertLess(self.p.stamina,100)
        self.m.input(0,dict(dx=1));x=self.p.x;self.advance(1)
        self.assertAlmostEqual(self.p.x-x,SPEED,delta=.1)


if __name__=='__main__':unittest.main()

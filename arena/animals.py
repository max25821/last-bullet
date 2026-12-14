"""Three peaceful companions share one route and keep a side-by-side formation."""
import math
import random

ANIMAL_MODELS=(
    dict(kind='dog',name='Собака',path='animals/dog.glb',height_m=.68,hpr=[180,0,0],
         reference_animation='Take 001',reference_frame=180,
         animations={'walk':dict(name='Take 001',start=180,end=209)},grounded=True,lane=-150,radius=40),
    dict(kind='cat',name='Кошка',path='animals/cat.glb',height_m=.65,hpr=[180,0,0],
         reference_animation='WalkCycle',reference_frame=0,
         animations={'walk':'WalkCycle','idle':'IdleNorm'},grounded=True,lane=0,radius=28),
    dict(kind='bear',name='Медведь',path='animals/bear.glb',height_m=1.4,hpr=[90,0,0],
         reference_animation='GltfAnimation 0',reference_frame=0,two_sided=True,unlit=True,grounded=True,
         animations={'walk':'GltfAnimation 0','run':dict(name='GltfAnimation 0',rate=1.9)},lane=150,radius=65),
)


def route_points(left=2400,right=7200,top=1800,bottom=5400):
    radius=300
    points=[(left+radius,top),(right-radius,top)]
    for cx,cy,start in ((right-radius,top+radius,-math.pi/2),(right-radius,bottom-radius,0),
                        (left+radius,bottom-radius,math.pi/2),(left+radius,top+radius,math.pi)):
        if start!=-math.pi/2:points.append((cx+radius*math.cos(start),cy+radius*math.sin(start)))
        for i in range(1,13):
            a=start+math.pi/2*i/12
            points.append((cx+radius*math.cos(a),cy+radius*math.sin(a)))
    return points[:-1]  # The last arc ends at the first point; do not duplicate it.


class AnimalGroup:
    def __init__(self,rng=None,avoid=None,clear=None):
        rng=rng or random.Random()
        left,right=rng.choice(((2400,4800),(4800,7200),(2400,7200)))
        top,bottom=rng.choice(((1800,3600),(3600,5400),(1800,5400)))
        self.route=route_points(left,right,top,bottom)
        lengths=[math.dist(a,b) for a,b in zip(self.route,self.route[1:]+self.route[:1])]
        self.speed=105.0;self.moving=True
        for _ in range(200):
            distance=rng.uniform(0,sum(lengths))
            for index,length in enumerate(lengths):
                if distance<=length:break
                distance-=length
            ax,ay=self.route[index];bx,by=self.route[(index+1)%len(self.route)]
            ratio=distance/length
            self.x,self.y=ax+(bx-ax)*ratio,ay+(by-ay)*ratio
            self.target=(index+1)%len(self.route)
            self.angle=math.atan2(by-ay,bx-ax)
            if avoid and math.dist((self.x,self.y),avoid)<900:continue
            if clear and not all(clear(a['x'],a['y'],spec['radius']) for a,spec in zip(self.snapshot(),ANIMAL_MODELS)):continue
            break
        else:raise ValueError('Не удалось выбрать свободную точку для животных')

    def step(self,dt):
        remaining=self.speed*dt
        while remaining>1e-8:
            tx,ty=self.route[self.target];dx,dy=tx-self.x,ty-self.y;distance=math.hypot(dx,dy)
            if distance<1e-6:
                self.target=(self.target+1)%len(self.route)
                continue
            travelled=min(distance,remaining)
            self.x+=dx/distance*travelled;self.y+=dy/distance*travelled;remaining-=travelled
            wanted=math.atan2(dy,dx)
            delta=(wanted-self.angle+math.pi)%math.tau-math.pi
            self.angle+=delta*(1-math.exp(-7*dt))

    def snapshot(self):
        nx,ny=-math.sin(self.angle),math.cos(self.angle)
        return [dict(index=i,kind=spec['kind'],name=spec['name'],
                     x=self.x+nx*spec['lane'],y=self.y+ny*spec['lane'],angle=self.angle,moving=self.moving)
                for i,spec in enumerate(ANIMAL_MODELS)]

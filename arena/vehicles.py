"""City vehicle physics and a repeating bear passenger / respawn sequence."""
from dataclasses import dataclass
import math
import heapq
from .engine import WORLD_W,WORLD_H,RADIUS,clamp

CAR_RADIUS=128
CAR_HALF_AXLE=155
ENTER_DISTANCE=390
BEAR_TRIGGER_DISTANCE=450
BURN_SECONDS=20.0
RESPAWN_SECONDS=20.0
WALK_SECONDS=8.0


@dataclass
class Car:
    index:int
    x:float
    y:float
    angle:float
    color:tuple
    speed:float=0
    steering:float=0
    distance:float=0
    stolen:bool=False
    scorched:bool=False

    def point(self,lateral=0,forward=0):
        c,s=math.cos(self.angle),math.sin(self.angle)
        return self.x+c*forward-s*lateral,self.y+s*forward+c*lateral

    def contains(self,x,y,radius=RADIUS):
        return any(math.hypot(x-px,y-py)<CAR_RADIUS+radius
                   for px,py in (self.point(0,d) for d in (-CAR_HALF_AXLE,0,CAR_HALF_AXLE)))


class Vehicles:
    def __init__(self,world):
        self.world=world
        self.cars=[Car(0,4660,3700,-math.pi/2,(.85,.16,.12)),
                   Car(1,6950,4180,math.pi/2,(.12,.41,.68)),
                   Car(2,4950,5750,0,(.85,.65,.16))]
        self.drivers={}
        self.bear_phase='walking';self.bear_car=None
        self.bear_x=self.bear_y=self.bear_angle=0
        self.burn_remaining=0.0
        self.respawn_remaining=0.0;self.walk_remaining=WALK_SECONDS
        self.bear_path=[];self.path_timer=0.0
        self._nav=None;self._nav_walls=None;self.bear_rejoining=False

    @property
    def driving(self):
        return self.drivers.get(0)

    @driving.setter
    def driving(self,car_index):
        if car_index is None:self.release(0)
        else:self.drivers[0]=car_index

    def release(self,index):
        car_index=self.drivers.pop(index,None)
        if car_index is not None:self.cars[car_index].speed=0

    def blocked(self,car,x,y,angle):
        c,s=math.cos(angle),math.sin(angle)
        for offset in (-CAR_HALF_AXLE,0,CAR_HALF_AXLE):
            px,py=x+c*offset,y+s*offset
            if self.world.blocked(px,py,CAR_RADIUS):return True
            if any(other.index!=car.index and other.contains(px,py,CAR_RADIUS) for other in self.cars):return True
        return False

    def blocks_player(self,x,y,z,radius):
        return z<185 and any(car.contains(x,y,radius) for car in self.cars)

    def nearest(self,player):
        nearby=[car for car in self.cars if math.hypot(car.x-player.x,car.y-player.y)<ENTER_DISTANCE]
        return min(nearby,key=lambda c:math.hypot(c.x-player.x,c.y-player.y)) if nearby else None

    def interact(self,index=0):
        p=self.world.players[index]
        if index in self.drivers:
            car=self.cars[self.drivers[index]]
            if abs(car.speed)>180:
                self.world.notify(p,'Сначала остановись, чтобы выйти из машины.');return False
            for lateral,forward in ((205,0),(-205,0),(0,-350),(0,350)):
                x,y=car.point(lateral,forward)
                if not self.world.blocked3d(x,y,0,RADIUS):
                    self.release(index)
                    p.x,p.y,p.z,p.vz=x,y,0,0;p.grounded=True;p.controls={}
                    self.world.notify(p,'Ты вышел из машины. E рядом — снова сесть.');return True
            self.world.notify(p,'Двери заблокированы. Отъедь немного от препятствия.');return False
        car=self.nearest(p)
        if car is None:return self.world.action(index,'talk')
        if car.index in self.drivers.values():
            self.world.notify(p,'За рулём уже есть игрок.');return False
        if not p.grounded or p.z>35:return False
        if not self.world.line_clear(p.x,p.y,car.x,car.y):return False
        self.drivers[index]=car.index;car.stolen=True;car.speed=0
        p.z=p.vz=0;p.grounded=True;p.sprinting=False;p.controls={}
        p.x,p.y=car.point(-62,-35);p.angle=car.angle
        self.world.notify(p,'Машина угнана! W/S — газ и задний ход, A/D — руль, пробел — тормоз. E — выйти.')
        return True

    def step(self,dt):
        for index,car_index in self.drivers.items():
            car=self.cars[car_index];p=self.world.players[index];controls=p.controls
            throttle=controls.get('throttle',0);steer=controls.get('steer',0);brake=controls.get('brake',False)
            car.steering=steer
            if brake:
                car.speed=math.copysign(max(0,abs(car.speed)-1900*dt),car.speed)
            elif throttle:
                car.speed=clamp(car.speed+throttle*850*dt,-450,1400)
            else:car.speed=math.copysign(max(0,abs(car.speed)-210*dt),car.speed)
            turn=steer*car.speed/650*dt
            angle=(car.angle+turn)%math.tau
            if not self.blocked(car,car.x,car.y,angle):car.angle=angle
            travel=car.speed*dt;steps=max(1,math.ceil(abs(travel)/18))
            for _ in range(steps):
                x=car.x+math.cos(car.angle)*travel/steps;y=car.y+math.sin(car.angle)*travel/steps
                if self.blocked(car,x,y,car.angle):car.speed=0;break
                car.x,car.y=x,y;car.distance+=travel/steps
            p.x,p.y=car.point(-62,-35);p.angle=car.angle;p.z=0;p.sprinting=False
        self.step_bear(dt)

    def nearest_free_car(self,x,y):
        available=[car for car in self.cars if car.index not in self.drivers.values() and math.hypot(car.x-x,car.y-y)<=BEAR_TRIGGER_DISTANCE]
        return min(available,key=lambda car:math.hypot(car.x-x,car.y-y)) if available else None

    def route_bear(self,start,goal):
        steps=max(1,math.ceil(math.dist(start,goal)/20))
        if all(not self.world.blocked(start[0]+(goal[0]-start[0])*i/steps,
                                     start[1]+(goal[1]-start[1])*i/steps,65) for i in range(steps+1)):
            return [goal]
        # A compact A* grid avoids taking a direct line through an entire block.
        layout=tuple(self.world.walls)
        if self._nav is None or layout!=self._nav_walls:
            self._nav_walls=layout
            self._nav={(x,y) for x in range(50,WORLD_W,100) for y in range(50,WORLD_H,100)
                       if not self.world.blocked(x,y,65)}
        if not self._nav:return []
        begin=min(self._nav,key=lambda p:math.dist(p,start))
        end=min(self._nav,key=lambda p:math.dist(p,goal))
        queue=[(0,begin)];costs={begin:0};previous={begin:None}
        while queue:
            _,current=heapq.heappop(queue)
            if current==end:break
            x,y=current
            for dx,dy in ((-100,0),(100,0),(0,-100),(0,100),(-100,-100),(-100,100),(100,-100),(100,100)):
                nxt=(x+dx,y+dy)
                if nxt not in self._nav:continue
                if dx and dy and ((x+dx,y) not in self._nav or (x,y+dy) not in self._nav):continue
                cost=costs[current]+math.hypot(dx,dy)
                if cost>=costs.get(nxt,math.inf):continue
                costs[nxt]=cost;previous[nxt]=current
                heapq.heappush(queue,(cost+math.dist(nxt,end),nxt))
        if end not in previous:return []
        path=[goal];current=end
        while current is not None:
            path.append(current);current=previous[current]
        path.reverse()
        return path

    def respawn_bear(self):
        friends=self.world.animals.snapshot();desired=friends[2]
        candidates=[(desired['x'],desired['y'])]
        for radius in (150,250,400,550):
            candidates.extend((desired['x']+math.cos(i*math.pi/4)*radius,
                               desired['y']+math.sin(i*math.pi/4)*radius) for i in range(8))
        for x,y in candidates:
            if self.world.blocked3d(x,y,0,55):continue
            if any(math.hypot(x-f['x'],y-f['y'])<95 for f in friends[:2]):continue
            self.bear_x,self.bear_y,self.bear_angle=x,y,desired['angle']
            self.bear_rejoining=math.hypot(x-desired['x'],y-desired['y'])>1
            self.respawn_remaining=0;self.bear_phase='walking';self.bear_car=None
            self.walk_remaining=WALK_SECONDS;self.bear_path=[]
            self.world.announce('Медведь снова гуляет рядом с кошкой и собакой.')
            return True
        return False

    def step_bear(self,dt):
        if self.bear_phase=='respawning':
            self.respawn_remaining=max(0,self.respawn_remaining-dt)
            if self.respawn_remaining<=1e-6:
                self.respawn_bear()
            return
        if self.bear_phase=='burning':
            self.burn_remaining=max(0,self.burn_remaining-dt)
            if self.burn_remaining<=1e-6:
                self.burn_remaining=0;self.bear_phase='respawning';self.respawn_remaining=RESPAWN_SECONDS
                self.cars[self.bear_car].scorched=True
                self.world.announce('Огонь погас. Медведь вернётся к друзьям через 20 секунд.')
            return
        if self.bear_phase=='walking':
            if self.bear_rejoining:
                desired=self.world.animals.snapshot()[2]
                dx,dy=desired['x']-self.bear_x,desired['y']-self.bear_y;distance=math.hypot(dx,dy)
                if distance<60:self.bear_rejoining=False
                else:
                    travel=min(200*dt,distance);self.bear_angle=math.atan2(dy,dx)
                    x=self.bear_x+dx/distance*travel;y=self.bear_y+dy/distance*travel
                    if not self.world.blocked3d(x,self.bear_y,0,55):self.bear_x=x
                    if not self.world.blocked3d(self.bear_x,y,0,55):self.bear_y=y
                return
            self.walk_remaining=max(0,self.walk_remaining-dt)
            if self.walk_remaining>1e-6:return
            bear=self.world.animals.snapshot()[2]
            car=self.nearest_free_car(bear['x'],bear['y'])
            if car is None:return
            self.bear_phase='chasing';self.bear_car=car.index
            self.bear_x,self.bear_y,self.bear_angle=bear['x'],bear['y'],bear['angle']
            self.bear_path=[];self.path_timer=0
            self.world.announce('Медведь побежал к ближайшей свободной машине.')
        # If the player took the chosen car, find another unoccupied one.
        if self.bear_car in self.drivers.values():
            car=self.nearest_free_car(self.bear_x,self.bear_y)
            if car is None:
                self.bear_phase='walking';self.bear_car=None;self.walk_remaining=2;return
            self.bear_car=car.index;self.path_timer=0;self.bear_path=[]
        car=self.cars[self.bear_car]
        tx,ty=car.point(190,-35)
        distance=math.hypot(tx-self.bear_x,ty-self.bear_y)
        if distance<85:
            self.bear_phase='burning';self.burn_remaining=BURN_SECONDS
            self.world.announce('Медведь сел в свободную машину. Огонь — 20 секунд!')
            return
        self.path_timer-=dt
        if self.path_timer<=0 or not self.bear_path:
            self.bear_path=self.route_bear((self.bear_x,self.bear_y),(tx,ty));self.path_timer=1.0
        while self.bear_path and math.dist(self.bear_path[0],(self.bear_x,self.bear_y))<35:self.bear_path.pop(0)
        if not self.bear_path:return
        target=self.bear_path[0];dx,dy=target[0]-self.bear_x,target[1]-self.bear_y
        distance=max(.001,math.hypot(dx,dy));self.bear_angle=math.atan2(dy,dx)
        travel=min(650*dt,distance);steps=max(1,math.ceil(travel/12))
        for _ in range(steps):
            step=travel/steps
            x=self.bear_x+dx/distance*step;y=self.bear_y+dy/distance*step
            if not self.world.blocked(x,self.bear_y,55):self.bear_x=x
            if not self.world.blocked(self.bear_x,y,55):self.bear_y=y

    def animals_snapshot(self):
        animals=self.world.animals.snapshot()
        if self.bear_phase=='walking':
            if self.bear_rejoining:animals[2].update(x=self.bear_x,y=self.bear_y,angle=self.bear_angle)
            return animals
        if self.bear_phase=='respawning':return animals[:2]
        bear=animals[2]
        if self.bear_phase=='chasing':
            bear.update(x=self.bear_x,y=self.bear_y,angle=self.bear_angle,running=True)
        else:
            car=self.cars[self.bear_car];x,y=car.point(62,-35)
            bear.update(x=x,y=y,angle=car.angle,moving=False,pose='seated',vehicle=car.index,
                        burning=True,burn_remaining=self.burn_remaining)
        return animals

    def snapshot(self):
        return [dict(index=c.index,x=c.x,y=c.y,angle=c.angle,color=c.color,speed=c.speed,
                     steering=c.steering,distance=c.distance,stolen=c.stolen,scorched=c.scorched,
                     occupied=c.index in self.drivers.values() or (self.bear_phase=='burning' and self.bear_car==c.index),
                     burn_remaining=self.burn_remaining if self.bear_phase=='burning' and self.bear_car==c.index else 0)
                for c in self.cars]

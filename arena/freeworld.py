"""Offline city exploration: peaceful pedestrians, no zone or card combat."""
from dataclasses import dataclass
import math

from .engine import Match, WORLD_W, WORLD_H, RADIUS, SPEED, SPRINT_SPEED, clamp, circle_rect
from .animals import AnimalGroup
from .vehicles import Vehicles

ROAD_X=(2400,4800,7200)
ROAD_Y=(1800,3600,5400)
PEDESTRIAN_COUNT=24
NAMES=('Алекс','Лена','Марк','Ника','Сэм','Мия','Дэн','Соня','Лео','Аня','Макс','Ева')
GREETINGS=('Привет! Хорошего дня.','Люблю гулять здесь у парка.','На перекрёстках лучше смотреть по сторонам.',
           'Сегодня отличная погода для прогулки.','Я просто вышел прогуляться.','В центре района есть фонтан.')


def city_layout():
    """Fixed footprints shared by collision and rendering, in centimetres."""
    buildings=[]
    for row,(ya,yb) in enumerate(zip((160,*ROAD_Y),( *ROAD_Y,WORLD_H-160))):
        for col,(xa,xb) in enumerate(zip((160,*ROAD_X),(*ROAD_X,WORLD_W-160))):
            if (row,col) in ((1,1),(2,2)):continue  # Two public green squares.
            margin=550
            x,y=xa+margin,ya+margin
            width,depth=xb-xa-2*margin,yb-ya-2*margin
            if width<300 or depth<300:continue
            buildings.append(dict(x=x,y=y,w=width,h=depth,height=550+((row*3+col)%4)*150,
                                  style=(row*4+col)%4))
    return buildings


def pedestrian_graph():
    xs=sorted(x+offset for x in ROAD_X for offset in (-420,420))
    ys=sorted(y+offset for y in ROAD_Y for offset in (-420,420))
    points=[(x,y) for y in ys for x in xs]
    edges={i:[] for i in range(len(points))}
    for row in range(len(ys)):
        for col in range(len(xs)):
            index=row*len(xs)+col
            for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
                nx,ny=col+dx,row+dy
                if 0<=nx<len(xs) and 0<=ny<len(ys):edges[index].append(ny*len(xs)+nx)
    return points,edges


@dataclass
class Pedestrian:
    index:int
    name:str
    x:float
    y:float
    node:int
    target:int
    speed:float
    angle:float=0
    pause:float=0
    talking:float=0
    moving:bool=False
    model:str=""


class FreeWorld(Match):
    width,height=WORLD_W,WORLD_H
    def __init__(self,seed=None,npc_count=PEDESTRIAN_COUNT):
        super().__init__(seed)
        self.configure_population({0},0)
        self.start()
        self.phase='playing';self.competitive=False
        self.buildings=city_layout()
        self.walls=[(b['x'],b['y'],b['w'],b['h']) for b in self.buildings]
        self.chests=[];self.fields=[];self.loot=[];self.projectiles=[];self.duels={};self.events.clear();self.feed.clear()
        self.players[0].x,self.players[0].y=4350,3600
        self.players[0].angle=-math.pi/2
        self.players[0].name='Игрок';self.players[0].deck.hand=[]
        self.players[0].cooldown=0
        self.points,self.edges=pedestrian_graph()
        self.vehicles=Vehicles(self)
        self.animals=AnimalGroup(self.rng,avoid=(self.players[0].x,self.players[0].y),
                                 clear=lambda x,y,r:not self.blocked3d(x,y,0,r))
        self.pedestrians=[]
        for i in range(npc_count):
            node=i*7%len(self.points);x,y=self.points[node]
            self.pedestrians.append(Pedestrian(i,NAMES[i%len(NAMES)],x,y,node,
                self.rng.choice(self.edges[node]),self.rng.uniform(95,145),pause=self.rng.uniform(0,2)))
        node=min(range(len(self.points)),key=lambda i:math.dist(self.points[i],(4350,3600)))
        x,y=self.points[node];target=self.rng.choice(self.edges[node]);tx,ty=self.points[target];distance=math.hypot(tx-x,ty-y)
        x+=(tx-x)/distance*150;y+=(ty-y)/distance*150
        self.pedestrians.append(Pedestrian(npc_count,'МИША',x,y,node,target,105,pause=2,model='misha'))
        self.notify(self.players[0],'Животные гуляют в случайной части района — ищи цветные точки на мини-карте.')

    def blocked3d(self,x,y,z,radius=RADIUS):
        return (x<radius or y<radius or x>WORLD_W-radius or y>WORLD_H-radius or
                any(z<b['height'] and circle_rect(x,y,radius,(b['x'],b['y'],b['w'],b['h'])) for b in self.buildings)
                or (hasattr(self,'vehicles') and self.vehicles.blocks_player(x,y,z,radius)))

    def input(self,index,data):
        if not isinstance(data,dict):return
        super().input(index,data)
        for key in ('throttle','steer'):
            value=data.get(key,0)
            self.players[index].controls[key]=clamp(value,-1,1) if type(value) in (float,int) and math.isfinite(value) else 0
        self.players[index].controls['brake']=data.get('brake') is True

    def action(self,index,action,slot=0,angle=None,expected=None,pitch=None):
        # During Match.start no action is called, so the world is initialized here.
        if index!=0 or action not in ('jump','talk','interact'):return False
        if action=='interact':return self.vehicles.interact()
        if self.vehicles.driving is not None:return False
        if action=='jump':return super().action(index,action)
        p=self.players[0]
        nearby=[n for n in self.pedestrians if math.hypot(n.x-p.x,n.y-p.y)<220]
        if not nearby:
            self.notify(p,'Подойди к прохожему ближе, чтобы поговорить.');return False
        npc=min(nearby,key=lambda n:math.hypot(n.x-p.x,n.y-p.y))
        npc.talking=3.5;npc.pause=max(npc.pause,3.5)
        npc.angle=math.atan2(p.y-npc.y,p.x-npc.x)
        self.notify(p,f'{npc.name}: '+('Здорово! Пойдём прогуляемся по району.' if npc.model=='misha' else GREETINGS[npc.index%len(GREETINGS)]))
        p.notice_time=3.5
        return True

    def step(self,dt):
        dt=clamp(dt,0,.05);self.time+=dt;self.elapsed+=dt
        p=self.players[0];p.notice_time=max(0,p.notice_time-dt)
        dx,dy=p.controls.get('dx',0),p.controls.get('dy',0)
        length=max(1,math.hypot(dx,dy));moving=math.hypot(dx,dy)>.1
        if p.stamina<1:p.sprint_exhausted=True
        if p.stamina>=24:p.sprint_exhausted=False
        p.sprinting=bool(p.controls.get('sprint') and moving and not p.sprint_exhausted)
        p.stamina=clamp(p.stamina+(-19 if p.sprinting else 13)*dt,0,100)
        if self.vehicles.driving is None:
            self.step_vertical(p,dt)
            speed=SPRINT_SPEED if p.sprinting else SPEED
            self.move(p,dx/length*speed*dt,dy/length*speed*dt)
            if moving:p.angle=math.atan2(dy,dx)
        p.pitch=p.controls.get('pitch',0)
        self.animals.step(dt)
        self.vehicles.step(dt)
        for n in self.pedestrians:
            n.pause=max(0,n.pause-dt);n.talking=max(0,n.talking-dt);n.moving=False
            if n.pause>0:continue
            tx,ty=self.points[n.target];dx,dy=tx-n.x,ty-n.y;distance=math.hypot(dx,dy)
            if distance<8:
                previous=n.node;n.node=n.target
                choices=[i for i in self.edges[n.node] if i!=previous] or self.edges[n.node]
                n.target=self.rng.choice(choices)
                n.pause=self.rng.uniform(.7,2.8) if self.rng.random()<.35 else 0
                continue
            # Yield briefly to the player instead of walking through them.
            if math.hypot(n.x-p.x,n.y-p.y)<65:continue
            travel=min(n.speed*dt,distance)
            if any(c.contains(n.x+dx/distance*travel,n.y+dy/distance*travel,35) for c in self.vehicles.cars):continue
            n.x+=dx/distance*travel;n.y+=dy/distance*travel
            n.angle=math.atan2(dy,dx);n.moving=True

    def snapshot(self,viewer=0):
        state=super().snapshot(viewer)
        state.update(mode='freeworld',buildings=self.buildings,animals=self.vehicles.animals_snapshot(),
            vehicles=self.vehicles.snapshot(),driving=self.vehicles.driving,bear_phase=self.vehicles.bear_phase,
            bear_respawn_remaining=self.vehicles.respawn_remaining,
            npcs=[dict(index=n.index,name=n.name,x=n.x,y=n.y,angle=n.angle,moving=n.moving,talking=n.talking,model=n.model)
                  for n in self.pedestrians])
        return state


class LocalWorldClient:
    """Same input/snapshot surface as the LAN client, entirely offline."""
    def __init__(self,name='Игрок',seed=None):
        self.world=FreeWorld(seed);self.world.players[0].name=name
        self.error='';self.ping=0;self.you=0;self.closed=False

    def snapshot(self):return self.world.snapshot(0)
    def step(self,dt):
        if not self.closed:self.world.step(dt)
    def input(self,dx=0,dy=0,angle=0,**flags):self.world.input(0,dict(dx=dx,dy=dy,angle=angle,**flags))
    def action(self,kind,slot=0,**kwargs):return self.world.action(0,kind,slot,**kwargs)
    def close(self):self.closed=True

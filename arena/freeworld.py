"""Shared city simulation for offline and network sessions."""
from dataclasses import dataclass
import math

from .animals import AnimalGroup
from .blackjack import Blackjack
from .engine import Match, Player, WORLD_W, WORLD_H, RADIUS, SPEED, SPRINT_SPEED, clamp, circle_rect
from .vehicles import Vehicles

ROAD_X=(2400,4800,7200)
ROAD_Y=(1800,3600,5400)
PEDESTRIAN_COUNT=24
START=(4350,3600)
DEALER=(2860,4935)
DEALER_DISTANCE=220
RESPAWN_DELAY=3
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
    capacity = 9
    width,height=WORLD_W,WORLD_H
    def __init__(self,seed=None,npc_count=PEDESTRIAN_COUNT,*,online=False):
        super().__init__(seed)
        self.configure_population(set(),0)
        self.phase='playing';self.competitive=False
        self.online=online
        self.blackjack={}
        self.armed=set()
        self.respawns={}
        self.points,self.edges=pedestrian_graph()
        self.vehicles=Vehicles(self)
        if not online:self.join(0,'Игрок')
        self.animals=AnimalGroup(self.rng,avoid=START,
                                 clear=lambda x,y,r:not self.blocked3d(x,y,0,r))
        self.pedestrians=[]
        for i in range(npc_count):
            node=i*7%len(self.points);x,y=self.points[node]
            self.pedestrians.append(Pedestrian(i,NAMES[i%len(NAMES)],x,y,node,
                self.rng.choice(self.edges[node]),self.rng.uniform(95,145),pause=self.rng.uniform(0,2)))
        node=min(range(len(self.points)),key=lambda i:math.dist(self.points[i],START))
        x,y=self.points[node];target=self.rng.choice(self.edges[node]);tx,ty=self.points[target];distance=math.hypot(tx-x,ty-y)
        x+=(tx-x)/distance*150;y+=(ty-y)/distance*150
        self.pedestrians.append(Pedestrian(npc_count,'МИША',x,y,node,target,105,pause=2,model='misha'))

    def build_map(self):
        self.buildings=city_layout()
        self.walls=[(b['x'],b['y'],b['w'],b['h']) for b in self.buildings]

    def spawn(self,index,name,kills=0,*,away=False):
        occupied=[(p.x,p.y) for p in self.players if p.index!=index and p.alive]
        across_street=((START[0]+x,START[1]+y) for x in (-350,-180,0,180) for y in (-320,-160,0,160,320))
        points=(START,*across_street,*self.points)
        clear=[pos for pos in points if not self.blocked3d(*pos,0)]
        def distance_to_player(pos):
            return min((math.dist(pos,other) for other in occupied),default=math.inf)
        if away:
            position=max(clear,key=distance_to_player)
        else:
            position=next((pos for pos in sorted(clear,key=lambda pos:math.dist(pos,START)) if distance_to_player(pos)>=90),clear[0])
        self.players[index]=Player(index,name,bot=False,x=position[0],y=position[1],angle=-math.pi/2,kills=kills)

    def join(self,index,name):
        self.spawn(index,name)
        self.notify(self.players[index],'Ищи торговца за зданием к юго-западу от старта.')

    def leave(self,index):
        self.players[index].active=False
        self.players[index].controls={}
        self.blackjack.pop(index,None)
        self.armed.discard(index)
        self.respawns.pop(index,None)
        self.vehicles.release(index)
        self.projectiles=[shot for shot in self.projectiles if shot['owner']!=index]

    def near_dealer(self,player):
        return (player.grounded and math.dist((player.x,player.y),DEALER)<DEALER_DISTANCE
                and self.line_clear(player.x,player.y,*DEALER))

    def blocked3d(self,x,y,z,radius=RADIUS):
        return (x<radius or y<radius or x>WORLD_W-radius or y>WORLD_H-radius or
                any(z<b['height'] and circle_rect(x,y,radius,(b['x'],b['y'],b['w'],b['h'])) for b in self.buildings)
                or (hasattr(self,'vehicles') and self.vehicles.blocks_player(x,y,z,radius)))

    def input(self,index,data):
        if not isinstance(data,dict):return
        if not self.players[index].alive or index in self.blackjack:return
        super().input(index,data)
        for key in ('throttle','steer'):
            value=data.get(key,0)
            self.players[index].controls[key]=clamp(value,-1,1) if type(value) in (float,int) and math.isfinite(value) else 0
        self.players[index].controls['brake']=data.get('brake') is True
        self.players[index].controls['fire']=data.get('fire') is True

    def action(self,index,action,slot=0,angle=None,expected=None,pitch=None,container=None,target=None):
        p=self.players[index]
        if not p.alive:return False
        game=self.blackjack.get(index)
        if game:
            if action=='blackjack_close':
                del self.blackjack[index]
                return True
            if action in ('blackjack_hit','blackjack_stand') and self.near_dealer(p) and game.play(action,expected):
                self.serial+=1
                game.turn=self.serial
                self.reward_weapon(index,game)
                return True
            return False
        driving=index in self.vehicles.drivers
        if action=='interact':
            if not driving and self.near_dealer(p):
                p.controls={}
                self.serial+=1
                self.blackjack[index]=Blackjack(self.rng,self.serial)
                self.reward_weapon(index,self.blackjack[index])
                return True
            return self.vehicles.interact(index)
        if driving:return False
        if action=='jump':return super().action(index,action)
        if action=='city_shoot':
            if not all(type(value) in (float,int) and -math.tau<=value<=math.tau for value in (angle,pitch)):
                return False
            return self.fire_pistol(p,angle,clamp(pitch,-1.25,1.25))
        if action!='talk':return False
        nearby=[n for n in self.pedestrians if math.hypot(n.x-p.x,n.y-p.y)<220]
        if not nearby:
            self.notify(p,'Подойди к прохожему ближе, чтобы поговорить.');return False
        npc=min(nearby,key=lambda n:math.hypot(n.x-p.x,n.y-p.y))
        npc.talking=3.5;npc.pause=max(npc.pause,3.5)
        npc.angle=math.atan2(p.y-npc.y,p.x-npc.x)
        self.notify(p,f'{npc.name}: '+('Здорово! Пойдём прогуляемся по району.' if npc.model=='misha' else GREETINGS[npc.index%len(GREETINGS)]))
        p.notice_time=3.5
        return True

    def reward_weapon(self,index,game):
        if game.result=='win':self.armed.add(index)

    def fire_pistol(self,player,angle,pitch):
        if player.index not in self.armed or player.shot_cooldown>1e-8:
            return False
        player.pitch=pitch
        self.shoot(player,'rifle',angle,pitch,power=34)
        return True

    def step(self,dt):
        dt=clamp(dt,0,.05);self.time+=dt;self.elapsed+=dt
        for index,when in list(self.respawns.items()):
            if self.time>=when:
                player=self.players[index]
                self.spawn(index,player.name,player.kills,away=True)
                del self.respawns[index]
        players=[p for p in self.players if p.alive]
        for player in players:self.step_player(player,dt)
        self.animals.step(dt)
        self.vehicles.step(dt)
        self.step_projectiles(dt)
        for player in players:
            if not player.alive:
                self.blackjack.pop(player.index,None)
                self.vehicles.release(player.index)
                self.respawns[player.index]=self.time+RESPAWN_DELAY
                self.event('death',player.x,player.y,player.index)
        self.step_pedestrians(players,dt)

    def step_player(self,p,dt):
        p.notice_time=max(0,p.notice_time-dt)
        p.shot_cooldown=max(0,p.shot_cooldown-dt)
        dx,dy=p.controls.get('dx',0),p.controls.get('dy',0)
        length=max(1,math.hypot(dx,dy));moving=math.hypot(dx,dy)>.1
        if p.stamina<1:p.sprint_exhausted=True
        if p.stamina>=24:p.sprint_exhausted=False
        p.sprinting=bool(p.controls.get('sprint') and moving and not p.sprint_exhausted)
        p.stamina=clamp(p.stamina+(-19 if p.sprinting else 13)*dt,0,100)
        if p.index not in self.vehicles.drivers:
            self.step_vertical(p,dt)
            speed=SPRINT_SPEED if p.sprinting else SPEED
            self.move(p,dx/length*speed*dt,dy/length*speed*dt)
            if p.index in self.armed and (p.controls.get('aim') or p.controls.get('fire')):
                p.angle,p.pitch=p.controls['angle'],p.controls['pitch']
                if p.controls.get('fire'):self.fire_pistol(p,p.angle,p.pitch)
            elif moving and p.shot_cooldown<=0:p.angle=math.atan2(dy,dx)

    def step_pedestrians(self,players,dt):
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
            if any(math.hypot(n.x-p.x,n.y-p.y)<65 for p in players):continue
            travel=min(n.speed*dt,distance)
            if any(c.contains(n.x+dx/distance*travel,n.y+dy/distance*travel,35) for c in self.vehicles.cars):continue
            n.x+=dx/distance*travel;n.y+=dy/distance*travel
            n.angle=math.atan2(dy,dx);n.moving=True

    def snapshot(self,viewer=0):
        state=super().snapshot(viewer)
        player=self.players[viewer]
        state.update(mode='freeworld',online=self.online,buildings=self.buildings,animals=self.vehicles.animals_snapshot(),
            vehicles=self.vehicles.snapshot(),driving=self.vehicles.drivers.get(viewer),bear_phase=self.vehicles.bear_phase,
            dealer=dict(x=DEALER[0],y=DEALER[1],near=self.near_dealer(player) and player.alive and viewer not in self.vehicles.drivers),
            blackjack=self.blackjack[viewer].snapshot() if viewer in self.blackjack else None,
            respawn=max(0,self.respawns.get(viewer,0)-self.time),
            bear_respawn_remaining=self.vehicles.respawn_remaining,
            npcs=[dict(index=n.index,name=n.name,x=n.x,y=n.y,angle=n.angle,moving=n.moving,talking=n.talking,model=n.model)
                  for n in self.pedestrians])
        for data,p in zip(state['players'],self.players):
            data.update(armed=p.index in self.armed,driving=self.vehicles.drivers.get(p.index),
                        moving=math.hypot(p.controls.get('dx',0),p.controls.get('dy',0))>.1,
                        aim=p.controls.get('aim',False) or p.controls.get('fire',False),
                        weapon_visible=p.index in self.armed and p.index not in self.blackjack and p.index not in self.vehicles.drivers)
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

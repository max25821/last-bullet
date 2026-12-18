"""Full-window over-the-shoulder shooter controller, mouse look and jumping."""

from collections import deque
import math
import time

import pygame as pg
from panda3d.core import ClockObject,Vec3,WindowProperties

from .engine import BODY_HEIGHT,MUZZLE_HEIGHT,WORLD_H,WORLD_W,clamp,wall_height
from .scene3d import Game3D
from . import terrain
from .ui import HEIGHT,WIDTH
from .world3d import SCALE,position


def ray_box(origin,direction,low,high,limit):
    """Distance to the first intersection, including a ray starting inside."""
    near,far=0.0,limit
    for axis in range(3):
        if abs(direction[axis])<1e-8:
            if origin[axis]<low[axis] or origin[axis]>high[axis]:return None
            continue
        a=(low[axis]-origin[axis])/direction[axis]
        b=(high[axis]-origin[axis])/direction[axis]
        near=max(near,min(a,b));far=min(far,max(a,b))
        if near>far:return None
    return near if far>=0 else None


def tunnel_ray_limit(origin,direction,limit):
    """Clip the camera or aim ray to the walls, ramp or ceiling below grade."""
    for tunnel in terrain.TUNNELS:
        limit = passage_ray_limit(tunnel,origin,direction,limit)
    return limit


def passage_ray_limit(tunnel,origin,direction,limit):
    low = Vec3(*position(tunnel.left-30,tunnel.south+30,terrain.TUNNEL_BOTTOM/SCALE-.3))
    high = Vec3(*position(tunnel.right+30,tunnel.north-30,.01))
    distance = ray_box(origin,direction,low,high,limit)
    if distance is None:
        return limit
    while distance <= limit:
        point = origin + direction*distance
        if terrain.underground_solid(point.x*SCALE+WORLD_W/2,WORLD_H/2-point.y*SCALE,point.z*SCALE,4):
            return max(0,distance-.08)
        distance += .08
        if distance > limit or any(point[i]<low[i]-.1 or point[i]>high[i]+.1 for i in range(3)):
            break
    return limit


class Shooter3D(Game3D):
    def __init__(self,offscreen=False,size=(1280,720)):
        self.mouse_locked=False
        self.fire_held=False
        self.ads=False
        self.inventory=False
        self.ignore_mouse_until=0
        self.frame_times=deque(maxlen=180)
        self._frame_clock=time.perf_counter()
        self._collider_layout=None
        self.colliders=[]
        self.city=None
        self.city_client=None
        super().__init__(offscreen=offscreen,size=size)
        self.yaw,self.pitch,self.distance=0,8,3.6
        self.camLens.setNearFar(.06,155)
        self.camLens.setFov(79)
        self.display_region.setClearColor((.54,.76,.96,1))
        self.fog.setColor(.58,.77,.91)
        self.fog.setLinearRange(35,125)
        self.hud.heights={}
        self.hud.fps=60
        self.hud.target_enemy=None
        self.hud.captured=False

    def _configure_input(self):
        super()._configure_input()
        for key in ('shift','lshift','rshift','alt','lalt','ralt','e','0'):
            self.accept(key,self.key_down,[key])
            self.accept(key+'-up',self.key_up,[key])
        self.accept('mouse1-up',self.left_up)

    def layout(self):
        if not self.win:return
        ww,wh=max(1,self.win.getXSize()),max(1,self.win.getYSize())
        scale=min(ww/WIDTH,wh/HEIGHT)
        self.overlay.setScale(WIDTH*scale/ww,1,HEIGHT*scale/wh)
        self.display_region.setDimensions(0,1,0,1)
        self.camLens.setAspectRatio(ww/wh)
        self._last_size=(ww,wh)

    def window_event(self,window):
        super().window_event(window)
        if hasattr(window,'getProperties') and not window.getProperties().getForeground():
            self.fire_held=self.ads=False
            if hasattr(self,'hud'):self.set_capture(False)

    def is_roaming(self):
        h=self.hud;s=h.state
        return bool(h.page=='game' and s and s['phase']=='playing' and
                    s['players'][s['you']]['alive'] and s['players'][s['you']]['duel'] is None
                    and not h.paused and not self.inventory and not s.get('blackjack')
                    and not (h.armed_card() and h.armed_card()["kind"]=="airstrike"))

    def set_capture(self,active):
        active=bool(active)
        if self.mouse_locked==active:return
        self.mouse_locked=active
        self.hud.captured=active
        self.ignore_mouse_until=time.monotonic()+.1
        if not active:self.fire_held=self.ads=False
        if not self.offscreen:
            props=WindowProperties()
            props.setCursorHidden(active)
            props.setMouseMode(WindowProperties.MConfined if active else WindowProperties.MAbsolute)
            self.win.requestProperties(props)
            if active:self.win.movePointer(0,self.win.getXSize()//2,self.win.getYSize()//2)

    def pointer(self):
        if self.mouse_locked:return (WIDTH/2,HEIGHT/2)
        return super().pointer()

    def look_delta(self,dx,dy):
        self.yaw=(self.yaw-dx*.13)%360
        self.pitch=clamp(self.pitch+dy*.12,-48,65)

    def update_look(self):
        if not self.mouse_locked or self.offscreen:return
        foreground=self.win.getProperties().getForeground()
        if not foreground:return
        pointer=self.win.getPointer(0)
        cx,cy=self.win.getXSize()//2,self.win.getYSize()//2
        dx,dy=pointer.getX()-cx,pointer.getY()-cy
        if time.monotonic()>=self.ignore_mouse_until:
            self.look_delta(dx,dy)
        self.win.movePointer(0,cx,cy)

    def key_down(self,key):
        self.keys.add(key)
        state=self.hud.state
        roaming=self.is_roaming()
        if state and state.get('mode')=='freeworld':
            if state.get('blackjack') and key in ('1','2','e','escape'):
                action={'1':'blackjack_hit','2':'blackjack_stand','e':'blackjack_close','escape':'blackjack_close'}[key]
                self.hud.trigger(action)
                return
            if key=='tab':return
            if roaming and key=='e':self.hud.client.action('interact');return
            if state.get('driving') is not None and key=='space':return
        if self.inventory and key in tuple('12345678'):return
        if key=='0' and self.hud.aiming:self.hud.aiming=None;return
        if key=='escape' and self.inventory:
            self.inventory=False;self.hud.reset_inventory_input();self.hud.open_chest=None
            return
        if state and state.get('mode')!='freeworld' and key=='e' and not self.hud.paused and state['players'][state['you']]['duel'] is None:
            if self.inventory:self.inventory=False;self.hud.reset_inventory_input();return
            you=state['players'][state['you']]
            boxes=[c for c in state.get('chests',[]) if 'cards' in c]
            if boxes:
                self.hud.open_chest=min(boxes,key=lambda c:math.hypot(c['x']-you['x'],c['y']-you['y']))['id'];self.inventory=True;self.hud.aiming=None
            else:self.hud.hint('Подойди к ящику ближе и нажми E.')
            return
        if key=='r' and self.hud.page=='game':
            return
        if key=='tab' and state and state['phase']=='playing' and state['players'][state['you']]['alive'] and state['players'][state['you']]['duel'] is None:
            self.inventory=not self.inventory;self.hud.reset_inventory_input()
            self.fire_held=False
            return
        if roaming and self.hud.client:
            if key=='space':self.hud.client.action('jump');return
            if key=='0':self.hud.aiming=None;return
        super().key_down(key)

    def left_click(self):
        point=self.pointer()
        if self.hud.strike_click(point) or self.hud.inventory_down(point):return
        if self.is_roaming():
            if self.hud.state.get('mode')=='freeworld':
                state=self.hud.state
                if state['driving'] is not None:return
                if state['players'][state['you']]['armed']:
                    self.fire_held=True
                    angle,pitch=self.aim_angles()
                    self.hud.client.action('city_shoot',angle=angle,pitch=pitch)
                else:self.hud.hint('Выиграй в блэкджек у торговца, чтобы получить оружие.')
                return
            if self.hud.armed_card():
                self.hud.shoot_at((WIDTH/2,HEIGHT/2))
            else:self.hud.hint('Выбери карту дальнего боя (1–8) или подойди для дуэли.')
            self.fire_held=False
        else:super().left_click()

    def left_up(self):
        self.hud.inventory_up(self.pointer())
        self.fire_held=False

    def right_down(self):
        if self.is_roaming():self.ads=True
        elif self.hud.aiming:self.hud.aiming=None

    def right_up(self):
        self.ads=False

    def zoom(self,amount):
        # Wheel selects a consumable slot; zoom belongs to right-button ADS.
        if self.is_roaming() and self.hud.state:
            hand=self.hud.state['players'][self.hud.state['you']]['hand']
            if hand:self.hud.selected=(self.hud.selected+(1 if amount>0 else -1))%len(hand)

    def update_colliders(self,state):
        heights=tuple(state.get('wall_heights', ())) or tuple(b['height'] for b in state.get('buildings',[]))
        layout=(tuple(tuple(w) for w in state['walls']),heights)
        if layout==self._collider_layout:return
        self._collider_layout=layout
        self.colliders=[]
        for i,(x,y,w,h) in enumerate(state['walls']):
            base = terrain.STATION_CEILING if (x,y,w,h) == terrain.STATION_ROOF and state.get('arena_layout') == terrain.LAYOUT else 0
            low=Vec3((x-WORLD_W/2)/SCALE,(WORLD_H/2-y-h)/SCALE,base/SCALE)
            height=heights[i] if heights else wall_height(i)
            high=Vec3((x+w-WORLD_W/2)/SCALE,(WORLD_H/2-y)/SCALE,height/SCALE)
            self.colliders.append((low,high))

    def aim_solution(self):
        state=self.hud.state
        if not state:return None,None
        origin=self.camera.getPos(self.render)
        direction=self.camera.getQuat(self.render).getForward()
        nearest=110.0
        enemy=None
        if direction.z<-.0001:
            ground=-origin.z/direction.z
            if ground>0:
                point=origin+direction*ground
                if (state.get('arena_layout') != terrain.LAYOUT or
                    terrain.ground_height(point.x*SCALE+WORLD_W/2,WORLD_H/2-point.y*SCALE,0)==0):
                    nearest=min(nearest,ground)
        if state.get('arena_layout') == terrain.LAYOUT:
            nearest=tunnel_ray_limit(origin,direction,nearest)
        for low,high in self.colliders:
            hit=ray_box(origin,direction,low,high,nearest)
            if hit is not None and hit<nearest:nearest=hit
        for player in state['players']:
            if player['index']==state['you'] or not player['alive'] or player['duel'] is not None:continue
            x,y=self.hud.positions.get(player['index'],(player['x'],player['y']))
            z=self.hud.heights.get(player['index'],player.get('z',0)/SCALE)
            center=Vec3(*position(x,y,z))
            low=center+Vec3(-.24,-.24,0)
            high=center+Vec3(.24,.24,BODY_HEIGHT/SCALE)
            hit=ray_box(origin,direction,low,high,nearest)
            if hit is not None and hit<nearest:
                nearest,enemy=hit,player['index']
        point=origin+direction*nearest
        return (point.x*SCALE+WORLD_W/2,WORLD_H/2-point.y*SCALE,point.z*SCALE),enemy

    def aim_angles(self):
        state=self.hud.state
        target,enemy=self.aim_solution()
        self.hud.target_enemy=enemy
        if not target or not state:return 0,0
        you=state['players'][state['you']]
        dx,dy=target[0]-you['x'],target[1]-you['y']
        dz=target[2]-you.get('z',0)-MUZZLE_HEIGHT
        return math.atan2(dy,dx),math.atan2(dz,max(.01,math.hypot(dx,dy)))

    def aim_point(self,pointer=None):
        target,_=self.aim_solution()
        return target[:2] if target else None

    def follow_camera(self,state,dt):
        you=state['players'][state['you']]
        target=you
        if not you['alive'] and state.get('mode')!='freeworld':
            alive=[p for p in state['players'] if p['alive']]
            target=next((p for p in alive if p['index']==self.hud.spectating),alive[0] if alive else you)
        car=next((c for c in state.get('vehicles',[]) if c['index']==state.get('driving')),None)
        if car:
            desired=Vec3(*position(car['x'],car['y'],1.75))
            if self.camera_target is None or (desired-self.camera_target).length()>5:self.camera_target=desired
            else:self.camera_target+=(desired-self.camera_target)*(1-math.exp(-12*dt))
            if not any(k in self.keys for k in ('alt','lalt','ralt')):
                wanted=(-math.degrees(car['angle'])-90)%360
                delta=(wanted-self.yaw+180)%360-180
                self.yaw=(self.yaw+delta*(1-math.exp(-3*dt)))%360
            yaw,pitch=math.radians(self.yaw),math.radians(clamp(self.pitch,8,35))
            forward=Vec3(-math.sin(yaw)*math.cos(pitch),math.cos(yaw)*math.cos(pitch),-math.sin(pitch))
            offset=-forward*7.2;direction=offset.normalized();safe=offset.length()
            for low,high in self.colliders:
                hit=ray_box(self.camera_target,direction,low,high,safe)
                if hit is not None:safe=max(1.2,hit-.2)
            self.camera.setPos(self.camera_target+direction*safe)
            self.camera.lookAt(self.camera_target+forward*2)
            self.camLens.setFov(82)
            return
        x,y=self.hud.positions.get(target['index'],(target['x'],target['y']))
        z=self.hud.heights.get(target['index'],target.get('z',0)/SCALE)
        desired=Vec3(*position(x,y,z+1.42))
        if self.camera_target is None or (desired-self.camera_target).length()>3:self.camera_target=desired
        else:self.camera_target+=(desired-self.camera_target)*(1-math.exp(-20*dt))
        yaw,pitch=math.radians(self.yaw),math.radians(self.pitch)
        forward=Vec3(-math.sin(yaw)*math.cos(pitch),math.cos(yaw)*math.cos(pitch),-math.sin(pitch))
        right=Vec3(math.cos(yaw),math.sin(yaw),0)
        offset=right*(.52 if self.ads else .72)-forward*(2.1 if self.ads else self.distance)
        length=offset.length()
        direction=offset/length
        safe=length
        for low,high in self.colliders:
            hit=ray_box(self.camera_target,direction,low-Vec3(.12,.12,.12),high+Vec3(.12,.12,.12),safe)
            if hit is not None:safe=max(.45,hit-.1)
        if state.get('arena_layout') == terrain.LAYOUT:
            safe=tunnel_ray_limit(self.camera_target,direction,safe)
        camera=self.camera_target+direction*safe
        floor = 0
        if state.get('arena_layout') == terrain.LAYOUT:
            floor = terrain.ground_height(camera.x*SCALE+WORLD_W/2,WORLD_H/2-camera.y*SCALE,camera.z*SCALE)
        camera.z=max(floor/SCALE+.12,camera.z)
        self.camera.setPos(camera)
        self.camera.lookAt(camera+forward*10)
        wanted_fov=61 if self.ads else (84 if you.get('sprinting') else 79)
        old=self.camLens.getHfov()
        self.camLens.setFov(old+(wanted_fov-old)*(1-math.exp(-15*dt)))

    def send_controls(self):
        if not self.hud.client:return
        dx,dy=self.movement()
        active=self.is_roaming()
        foreground=True if self.offscreen else self.win.getProperties().getForeground()
        if not active or not foreground:dx=dy=0
        if self.hud.state and self.hud.state.get('driving') is not None:
            throttle=int(bool(self.keys & {'w','arrow_up'}))-int(bool(self.keys & {'s','arrow_down'}))
            steer=int(bool(self.keys & {'d','arrow_right'}))-int(bool(self.keys & {'a','arrow_left'}))
            enabled=active and foreground
            self.hud.client.input(throttle=throttle if enabled else 0,steer=steer if enabled else 0,
                                  brake='space' in self.keys or not enabled)
            return
        angle,pitch=self.aim_angles()
        sprint=any(key in self.keys for key in ('shift','lshift','rshift'))
        state=self.hud.state
        city_armed=bool(state and state.get('mode')=='freeworld' and state['players'][state['you']]['armed'])
        fire=city_armed and self.fire_held and active and foreground
        city_aim=city_armed and (self.ads or fire)
        if not city_aim and not self.hud.armed_card() and (dx or dy):angle=math.atan2(dy,dx)
        self.hud.client.input(dx,dy,angle,fire=fire,
                              pitch=pitch,sprint=sprint and active,aim=self.ads and active)

    def tick(self,task):
        now=time.perf_counter()
        interval=now-self._frame_clock
        self._frame_clock=now
        if 0<interval<.2:self.frame_times.append(interval)
        dt=min(ClockObject.getGlobalClock().getDt(),.05)
        if not self.win:return task.done
        size=self.win.getXSize(),self.win.getYSize()
        if size!=self._last_size:self.layout()
        self.set_capture(self.is_roaming())
        self.update_look()
        self.hud.mouse=self.pointer()
        self.hud.events()
        if getattr(self.hud.client,'step',None):self.hud.client.step(dt)
        self.hud.receive(dt)
        state=self.hud.state
        if state and self.hud.page=='game' and state['phase']!='waiting':
            is_city=state.get('mode')=='freeworld'
            if is_city and self.city_client is not self.hud.client:self.open_city_scene()
            if self.city:self.city.root.show() if is_city else self.city.root.hide()
            self.world.root.hide() if is_city else self.world.root.show()
            self.update_colliders(state)
            for p in state['players']:
                actual=p.get('z',0)/SCALE
                old=self.hud.heights.get(p['index'],actual)
                self.hud.heights[p['index']]=old+(actual-old)*(1-math.exp(-30*dt))
            self.follow_camera(state,dt)
            if is_city:self.city.update(state,dt)
            else:self.world.update(state,dt,None)
            you=state['players'][state['you']]
            if self.inventory and (you['duel'] is not None or not you['alive'] or state['phase']!='playing'):
                self.inventory=False
                self.hud.reset_inventory_input()
            actor=self.world.actors.get(state['you'])
            if actor and you['alive'] and not is_city:
                eye=actor['root'].getPos(self.render)+Vec3(0,0,1.42)
                if (self.camera.getPos(self.render)-eye).length()<1:actor['root'].hide()
            self.send_controls()
        else:
            self.world.root.hide()
            if self.city:self.city.root.hide()
            self.camera_target=None
            self.send_controls()
        self.set_capture(self.is_roaming())
        self.ui_timer-=dt
        if self.ui_timer<=0:
            self.ui_timer=1/20
            self.hud.fps=1/(sum(self.frame_times)/len(self.frame_times)) if self.frame_times else 60
            self.hud.draw()
            self.hud_texture.setRamImageAs(pg.image.tobytes(self.hud.canvas,'RGBA',True),'RGBA')
        if not self.hud.running:
            self.userExit()
            return task.done
        return task.cont

    def close(self):
        if self.city:self.city.close();self.city=None
        if not self._closing:self.set_capture(False)
        super().close()

    def start_freeworld(self):
        from .freeworld import LocalWorldClient
        self.hud.disconnect()
        self.hud.client=LocalWorldClient(self.hud.name.strip() or 'Игрок')
        self.hud.state=self.hud.client.snapshot()
        self.hud.page='game'
        self.open_city_scene()

    def open_city_scene(self):
        from .city3d import CityWorld
        if self.city:self.city.close()
        self.city=CityWorld(self)
        self.city_client=self.hud.client
        self.keys.clear();self.inventory=False;self.ads=self.fire_held=False
        self.hud.heights.clear()
        self.yaw,self.pitch,self.distance=0,8,3.6
        self.camera_target=None;self._collider_layout=None

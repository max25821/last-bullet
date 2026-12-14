"""Panda3D scene and input controller around the existing LAN/card rules."""

import math
import os
from pathlib import Path
import time

os.environ['SDL_VIDEODRIVER']='dummy'
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT','1')
import pygame as pg
from panda3d.core import (AmbientLight, AntialiasAttrib, ClockObject, DirectionalLight,
                         Fog, KeyboardButton, ModifierButtons, Plane, Point2, Point3,
                         Texture, TransparencyAttrib, Vec3, Vec4, WindowProperties,
                         CardMaker, loadPrcFileData)
from direct.showbase.ShowBase import ShowBase

from . import VERSION
from .engine import WORLD_H,WORLD_W,clamp
from .hud3d import HUD
from .ui import HEIGHT,VIEW,WIDTH
from .world3d import SCALE,World,position


class Game3D(ShowBase):
    def __init__(self,offscreen=False,size=(1280,800)):
        loadPrcFileData('', '\n'.join([
            'window-title Последняя карта 3D · '+VERSION,
            f'win-size {size[0]} {size[1]}',
            'audio-library-name null','sync-video false','show-frame-rate-meter false',
            'framebuffer-multisample true','multisamples 2','textures-power-2 none',
            'notify-level warning','gl-check-errors false',
        ]))
        super().__init__(windowType='offscreen' if offscreen else None)
        self.disableMouse()
        self.setBackgroundColor(.055,.075,.095,1)
        self.offscreen=offscreen
        self.hud=HUD(self)
        self.world=World(self,self.hud)
        self.keys=set()
        self.yaw=0.0
        self.pitch=49.0
        self.distance=6.2
        self.camera_target=None
        self.ui_timer=0
        self.rmb_start=None
        self.rmb_last=None
        self.dragged=False
        self.fullscreen=False
        self._closing=False
        self._last_size=None
        self._demo_state=None
        self.camLens.setNearFar(.08,110)
        self.camLens.setFov(61)
        self.camLens.setAspectRatio(VIEW.w/VIEW.h)
        self.render.setAntialias(AntialiasAttrib.MAuto)
        ambient=AmbientLight('sky-bounce')
        ambient.setColor((.52,.57,.61,1))
        self.render.setLight(self.render.attachNewNode(ambient))
        sun=DirectionalLight('late-afternoon-sun')
        sun.setColor((.95,.86,.67,1))
        self.sun=self.render.attachNewNode(sun)
        self.sun.setHpr(-38,-57,0)
        self.render.setLight(self.sun)
        self.fog=Fog('distance-haze')
        self.fog.setColor(.47,.57,.59)
        self.fog.setLinearRange(15,45)
        self.render.setFog(self.fog)
        # HUD is a single unlit RGBA texture over the real 3D viewport.
        self.hud_texture=Texture('card-interface')
        self.hud_texture.setup2dTexture(WIDTH,HEIGHT,Texture.TUnsignedByte,Texture.FRgba8)
        self.hud_texture.setMinfilter(Texture.FTLinear)
        self.hud_texture.setMagfilter(Texture.FTLinear)
        cm=CardMaker('hud-overlay')
        cm.setFrame(-1,1,-1,1)
        self.overlay=self.render2d.attachNewNode(cm.generate())
        self.overlay.setTexture(self.hud_texture,1)
        self.overlay.setTransparency(TransparencyAttrib.MAlpha)
        self.overlay.setDepthTest(False)
        self.overlay.setDepthWrite(False)
        self.overlay.setLightOff()
        self.overlay.setBin('fixed',100)
        self.display_region=self.camNode.getDisplayRegion(0)
        self.display_region.setClearColorActive(True)
        self.display_region.setClearColor((.47,.57,.59,1))
        self._configure_input()
        self.layout()
        ClockObject.getGlobalClock().setMode(ClockObject.MLimited)
        ClockObject.getGlobalClock().setFrameRate(60)
        self.taskMgr.add(self.tick,'card-royale-3d')

    def _configure_input(self):
        if self.mouseWatcherNode:
            self.mouseWatcherNode.setModifierButtons(ModifierButtons())
        for thrower in self.buttonThrowers or ():
            thrower.node().setModifierButtons(ModifierButtons())
            thrower.node().setKeystrokeEvent('hud-text-input')
        self.accept('hud-text-input',self.text_input)
        ordinary=list('wasdqfmrav')+list('12345678')+[
            'escape','enter','tab','space','backspace','f11',
            'arrow_up','arrow_down','arrow_left','arrow_right']
        for key in set(ordinary):
            self.accept(key,self.key_down,[key])
            self.accept(key+'-up',self.key_up,[key])
        self.accept('backspace-repeat',self.key_down,['backspace'])
        # Physical WASD also works if a user changes the keyboard layout.
        for key in 'wasd':
            self.accept('raw-'+key,self.raw_down,[key])
            self.accept('raw-'+key+'-up',self.key_up,[key])
        self.accept('mouse1',self.left_click)
        self.accept('mouse3',self.right_down)
        self.accept('mouse3-up',self.right_up)
        self.accept('wheel_up',self.zoom,[-.45])
        self.accept('wheel_down',self.zoom,[.45])
        self.accept('window-event',self.window_event)

    def layout(self):
        if not self.win:return
        ww,wh=max(1,self.win.getXSize()),max(1,self.win.getYSize())
        scale=min(ww/WIDTH,wh/HEIGHT)
        width,height=WIDTH*scale,HEIGHT*scale
        ox,oy=(ww-width)/2,(wh-height)/2
        self.overlay.setScale(width/ww,1,height/wh)
        left=(ox+VIEW.x*scale)/ww
        right=(ox+VIEW.right*scale)/ww
        bottom=1-(oy+VIEW.bottom*scale)/wh
        top=1-(oy+VIEW.y*scale)/wh
        self.display_region.setDimensions(left,right,bottom,top)
        self.camLens.setAspectRatio(VIEW.w/VIEW.h)
        self._last_size=(ww,wh)

    def window_event(self,window):
        if not window:return
        self.layout()
        if hasattr(window,'getProperties'):
            properties=window.getProperties()
            if not properties.getForeground():
                self.keys.clear()
                self.rmb_start=self.rmb_last=None

    def pointer(self):
        if not self.mouseWatcherNode or not self.mouseWatcherNode.hasMouse():
            return self.hud.mouse
        mouse=self.mouseWatcherNode.getMouse()
        ww,wh=self.win.getXSize(),self.win.getYSize()
        scale=min(ww/WIDTH,wh/HEIGHT)
        x=(mouse.x+1)*ww/2
        y=(1-mouse.y)*wh/2
        return ((x-(ww-WIDTH*scale)/2)/scale,(y-(wh-HEIGHT*scale)/2)/scale)

    def modifiers(self):
        if not self.mouseWatcherNode:return 0
        mod=0
        if self.mouseWatcherNode.isButtonDown(KeyboardButton.control()):mod|=pg.KMOD_CTRL
        if self.mouseWatcherNode.isButtonDown(KeyboardButton.meta()):mod|=pg.KMOD_META
        return mod

    def raw_down(self,key):
        self.keys.add(key)

    def key_down(self,key):
        self.keys.add(key)
        if key=='f11':
            if not self.offscreen:
                self.fullscreen=not self.fullscreen
                props=WindowProperties()
                props.setFullscreen(self.fullscreen)
                if not self.fullscreen:props.setSize(1280,800)
                self.win.requestProperties(props)
            return
        if key=='r' and self.hud.page=='game':
            self.yaw,self.pitch,self.distance=0,49,6.2
            return
        aliases={'escape':pg.K_ESCAPE,'enter':pg.K_RETURN,'tab':pg.K_TAB,
                 'space':pg.K_SPACE,'backspace':pg.K_BACKSPACE,
                 'arrow_up':pg.K_UP,'arrow_down':pg.K_DOWN,
                 'arrow_left':pg.K_LEFT,'arrow_right':pg.K_RIGHT}
        code=aliases.get(key,ord(key) if len(key)==1 else None)
        if code is not None:
            pg.event.post(pg.event.Event(pg.KEYDOWN,key=code,mod=self.modifiers()))

    def key_up(self,key):
        self.keys.discard(key)

    def text_input(self,text):
        if self.hud.page=='menu' and self.hud.focus and not self.modifiers():
            pg.event.post(pg.event.Event(pg.TEXTINPUT,text=text))

    def left_click(self):
        pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN,button=1,pos=self.pointer()))

    def right_down(self):
        point=self.pointer()
        if self.hud.page=='game' and not self.hud.paused and VIEW.collidepoint(point):
            self.rmb_start=self.rmb_last=point
            self.dragged=False
        else:
            pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN,button=3,pos=point))

    def right_up(self):
        if self.rmb_start is not None and not self.dragged and self.hud.aiming:
            self.hud.aiming=None
        self.rmb_start=self.rmb_last=None

    def zoom(self,amount):
        if self.hud.page=='game':self.distance=clamp(self.distance+amount,3.6,10.5)

    def aim_point(self,pointer=None):
        point=pointer if pointer is not None else self.hud.mouse
        if not VIEW.collidepoint(point):return None
        mx=(point[0]-VIEW.x)/VIEW.w*2-1
        my=1-(point[1]-VIEW.y)/VIEW.h*2
        near,far=Point3(),Point3()
        if not self.camLens.extrude(Point2(mx,my),near,far):return None
        near=self.render.getRelativePoint(self.camera,near)
        far=self.render.getRelativePoint(self.camera,far)
        hit=Point3()
        # Bullets travel at torso height; pointing at a torso aims at that actor.
        if not Plane(Vec3(0,0,1),Point3(0,0,.5)).intersectsLine(hit,near,far):return None
        return (hit.x*SCALE+WORLD_W/2,WORLD_H/2-hit.y*SCALE)

    def movement(self):
        right=int('d' in self.keys or 'arrow_right' in self.keys)-int('a' in self.keys or 'arrow_left' in self.keys)
        forward=int('w' in self.keys or 'arrow_up' in self.keys)-int('s' in self.keys or 'arrow_down' in self.keys)
        angle=math.radians(self.yaw)
        x=math.cos(angle)*right-math.sin(angle)*forward
        y=math.sin(angle)*right+math.cos(angle)*forward
        length=max(1,math.hypot(x,y))
        return x/length,-y/length

    def send_controls(self):
        hud=self.hud
        if not hud.client:return
        dx,dy=self.movement()
        foreground=True
        if hasattr(self.win,'getProperties'):foreground=self.win.getProperties().getForeground()
        if hud.paused or not foreground:dx=dy=0
        state=hud.state
        you=state['players'][state['you']] if state else None
        angle=math.atan2(dy,dx) if dx or dy else (you['angle'] if you else 0)
        target=self.aim_point()
        if hud.aiming and target and you:
            angle=math.atan2(target[1]-you['y'],target[0]-you['x'])
        hud.client.input(dx,dy,angle)

    def follow_camera(self,state,dt):
        you=state['players'][state['you']]
        target=you
        if not you['alive']:
            alive=[p for p in state['players'] if p['alive']]
            target=next((p for p in alive if p['index']==self.hud.spectating),alive[0] if alive else you)
        x,y=self.hud.positions.get(target['index'],(target['x'],target['y']))
        desired=Vec3(*position(x,y,.52))
        if self.camera_target is None or (desired-self.camera_target).length()>1.8:self.camera_target=desired
        else:self.camera_target+=(desired-self.camera_target)*(1-math.exp(-9*dt))
        yaw,pitch=math.radians(self.yaw),math.radians(self.pitch)
        horizontal=math.cos(pitch)*self.distance
        offset=Vec3(math.sin(yaw)*horizontal,-math.cos(yaw)*horizontal,math.sin(pitch)*self.distance)
        self.camera.setPos(self.camera_target+offset)
        self.camera.lookAt(self.camera_target)

    def tick(self,task):
        dt=min(ClockObject.getGlobalClock().getDt(),.05)
        if not self.win:return task.done
        size=self.win.getXSize(),self.win.getYSize()
        if size!=self._last_size:self.layout()
        pointer=self.pointer()
        self.hud.mouse=pointer
        if self.rmb_last is not None:
            dx,dy=pointer[0]-self.rmb_last[0],pointer[1]-self.rmb_last[1]
            if math.hypot(pointer[0]-self.rmb_start[0],pointer[1]-self.rmb_start[1])>4:self.dragged=True
            if self.dragged:
                self.yaw-=dx*.26
                self.pitch=clamp(self.pitch+dy*.18,28,68)
            self.rmb_last=pointer
        self.hud.events()
        self.hud.receive(dt)
        state=self.hud.state
        self.send_controls()
        if state and self.hud.page=='game' and state['phase']!='waiting':
            self.world.root.show()
            self.follow_camera(state,dt)
            self.world.update(state,dt,self.aim_point())
        else:
            self.world.root.hide()
            self.camera_target=None
        self.ui_timer-=dt
        if self.ui_timer<=0:
            self.ui_timer=1/30
            self.hud.draw()
            self.hud_texture.setRamImageAs(pg.image.tobytes(self.hud.canvas,'RGBA',True),'RGBA')
        if not self.hud.running:
            self.userExit()
            return task.done
        return task.cont

    def connect(self,mode):
        self.hud.connect(mode)

    def screenshot(self,path):
        self.graphicsEngine.renderFrame()
        self.graphicsEngine.renderFrame()
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        if not self.win.getScreenshot().write(str(Path(path).resolve())):
            raise RuntimeError('Не удалось сохранить изображение 3D-сцены')

    def close(self):
        if self._closing:return
        self._closing=True
        self.taskMgr.remove('card-royale-3d')
        self.hud.disconnect()
        pg.quit()
        self.destroy()

    def userExit(self):
        self.taskMgr.stop()
        self.close()

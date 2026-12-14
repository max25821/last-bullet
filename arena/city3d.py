"""Compact walkable district, peaceful people and optional external models."""
import math
import pygame as pg
from panda3d.core import CardMaker,TextNode, TransparencyAttrib,Vec3

from .assets3d import AssetLibrary
from .freeworld import ROAD_X,ROAD_Y
from .geometry3d import Shapes,mesh
from .engine import WORLD_W,WORLD_H
from .pistol3d import CityPistol
from .ui import PLAYER_COLORS
from .world3d import SCALE,position,texture_from_surface,update_projectile_models
from .vehicle3d import VehicleRenderer


class CityWorld:
    def __init__(self,base):
        self.base=base;self.shapes=Shapes();self.assets=AssetLibrary(base.loader)
        self.root=base.render.attachNewNode('free-city')
        self.static=self.root.attachNewNode('district')
        self.people={};self.animals={};self.models=[];self.layout=None;self.time=0
        self.dealer=None;self.shots={}
        self.smooth=self.shapes.make_sphere(18,10)
        self.vehicles=VehicleRenderer(self)

    def label(self,text,x,y,z,size=.45,color=(.88,.91,.85,1)):
        node=TextNode('district-sign');node.setText(text);node.setAlign(TextNode.ACenter)
        node.setTextColor(*color)
        label=self.static.attachNewNode(node);label.setPos(x,y,z);label.setScale(size);label.setLightOff()
        return label

    def tree(self,x,y):
        self.shapes.add(self.static,shape='cylinder',pos=(x,y,0),scale=(.13,.13,2.3),color=(.39,.25,.15,1))
        for i in range(5):
            a=math.tau*i/5
            leaf=self.smooth.copyTo(self.static)
            leaf.setPos(x+math.cos(a)*.42,y+math.sin(a)*.42,2.45)
            leaf.setScale(.72,.25,.22);leaf.setH(math.degrees(a));leaf.setColor(.2,.43+.025*(i%2),.25,1)
        self.shapes.add(self.static,shape='cylinder',pos=(x,y,.01),scale=(.7,.7,.12),color=(.78,.77,.69,1))

    def bench(self,x,y,h=0):
        root=self.static.attachNewNode('bench');root.setPos(x,y,0);root.setH(h)
        for side in (-1,1):
            self.shapes.add(root,pos=(side*.55,0,.25),scale=(.08,.5,.5),color=(.18,.23,.24,1))
        for offset in (-.17,0,.17):
            self.shapes.add(root,pos=(0,offset,.5),scale=(1.5,.13,.08),color=(.52,.33,.19,1))
        self.shapes.add(root,pos=(0,.22,.82),scale=(1.5,.08,.4),color=(.52,.33,.19,1))

    def build(self,state):
        self.layout=tuple(tuple(b.values()) for b in state['buildings'])
        add=self.shapes.add
        add(self.static,pos=(0,0,-.12),scale=(WORLD_W/SCALE,WORLD_H/SCALE,.2),color=(.68,.74,.59,1))
        # Wide avenues, raised-looking but walkable pavement, painted crossings.
        for axis,roads,span in ((0,ROAD_X,WORLD_H/SCALE),(1,ROAD_Y,WORLD_W/SCALE)):
            crossings=sorted((WORLD_H/2-r)/SCALE for r in ROAD_Y) if axis==0 else sorted((r-WORLD_W/2)/SCALE for r in ROAD_X)
            for road in roads:
                center=(road-WORLD_W/2)/SCALE if axis==0 else (WORLD_H/2-road)/SCALE
                pos=(center,0,.006) if axis==0 else (0,center,.006)
                add(self.static,pos=pos,scale=(5.8,span,.012) if axis==0 else (span,5.8,.012),color=(.22,.25,.28,1))
                segments=[];start=-span/2
                for crossing in crossings:
                    segments.append((start,crossing-5.4));start=crossing+5.4
                segments.append((start,span/2))
                for offset in (-4.1,4.1):
                    for low,high in segments:
                        if high<=low:continue
                        pos=(center+offset,(low+high)/2,.018) if axis==0 else ((low+high)/2,center+offset,.018)
                        scale=(2.4,high-low,.012) if axis==0 else (high-low,2.4,.012)
                        add(self.static,pos=pos,scale=scale,color=(.76,.75,.69,1))
                for i in range(-int(span/2)+1,int(span/2),3):
                    if any(abs(i-c)<5.4 for c in crossings):continue
                    pos=(center,i,.023) if axis==0 else (i,center,.023)
                    add(self.static,pos=pos,scale=(.06,1,.01) if axis==0 else (1,.06,.01),color=(.96,.83,.45,1))
        for rx in ROAD_X:
            for ry in ROAD_Y:
                x,y,_=position(rx,ry)
                for side in (-1,1):
                    for j in range(-3,4):
                        add(self.static,pos=(x+j*.65,y+side*3.1,.035),scale=(.4,1.25,.012),color=(.92,.91,.83,1))
                        add(self.static,pos=(x+side*3.1,y+j*.65,.035),scale=(1.25,.4,.012),color=(.92,.91,.83,1))
        palette=((.85,.72,.55,1),(.72,.8,.81,1),(.88,.6,.48,1),(.83,.83,.72,1))
        for i,b in enumerate(state['buildings']):
            x,y,_=position(b['x']+b['w']/2,b['y']+b['h']/2)
            width,depth,height=b['w']/SCALE,b['h']/SCALE,b['height']/SCALE
            imported=self.assets.load(self.static,'buildings',i,height=height,footprint=(width,depth))
            if imported:
                imported.root.setPos(x,y,0);self.models.append(imported);continue
            add(self.static,pos=(x,y,height/2),scale=(width,depth,height),color=palette[b['style']])
            add(self.static,pos=(x,y,.15),scale=(width+.15,depth+.15,.3),color=(.55,.57,.56,1))
            add(self.static,pos=(x,y,height),scale=(width+.4,depth+.4,.23),color=(.8,.8,.73,1))
            for z in range(2,int(height),2):
                for wx in range(-int(width/2)+1,int(width/2),2):
                    add(self.static,pos=(x+wx,y-depth/2-.025,z+.1),scale=(.9,.04,1.05),color=(.19,.32,.38,1))
                    add(self.static,pos=(x+wx,y-depth/2-.06,z+.1),scale=(.045,.025,1.05),color=(.83,.85,.8,1))
            # Street-facing doors, fabric awning and a simple hipped roof on villas.
            add(self.static,pos=(x,y-depth/2-.05,1),scale=(.9,.06,1.9),color=(.25,.25,.25,1))
            add(self.static,pos=(x,y-depth/2-.5,2.25),scale=(2.5,1.1,.13),color=(.25,.54,.49,1))
            if b['style']%2:
                roof=mesh('hip-roof',[(-width/2,-depth/2,0),(width/2,-depth/2,0),(width/2,depth/2,0),(-width/2,depth/2,0),(0,0,1.1)],
                          [(0,1,4),(1,2,4),(2,3,4),(3,0,4)])
                roof.reparentTo(self.static);roof.setPos(x,y,height+.1);roof.setColor(.58,.31,.23,1)
        # Parks, fountain, benches and palms at the two empty city blocks.
        for px,py in ((3600,2700),(6000,4500)):
            x,y,_=position(px,py)
            add(self.static,pos=(x,y,.025),scale=(12,6,.04),color=(.31,.52,.32,1))
            for dx,dy in ((-4,-2),(4,2),(-4,2),(4,-2)):self.tree(x+dx,y+dy)
            self.bench(x-2,y-1,90);self.bench(x+2,y+1,-90)
        fx,fy,_=position(3600,2700)
        add(self.static,shape='cylinder',pos=(fx,fy,.03),scale=(1.35,1.35,.35),color=(.73,.75,.73,1))
        add(self.static,shape='cylinder',pos=(fx,fy,.38),scale=(1.12,1.12,.025),color=(.26,.65,.76,1))
        add(self.static,shape='cylinder',pos=(fx,fy,.35),scale=(.15,.15,1.3),color=(.78,.78,.7,1))
        add(self.static,shape='sphere',pos=(fx,fy,1.6),scale=(.25,.25,.18),color=(.48,.8,.86,1))
        for rx in ROAD_X:
            for ry in ROAD_Y:
                x,y,_=position(rx-410,ry+470)
                self.tree(x,y)
                add(self.static,shape='cylinder',pos=(x+1.5,y,0),scale=(.05,.05,3.4),color=(.26,.3,.31,1))
                add(self.static,shape='sphere',pos=(x+1.5,y,3.45),scale=(.17,.17,.23),color=(1,.92,.62,1))
        self.static.flattenStrong()
        self.dealer=self.make_person('dealer',2)
        self.dealer['root'].setPos(*position(state['dealer']['x'],state['dealer']['y']))
        self.nameplate(self.dealer,'ТОРГОВЕЦ',(255,195,99))

    def nameplate(self,actor,name,color):
        if actor.get('name')==name:return
        if 'label' in actor:actor['label'].removeNode()
        actor['name']=name
        marker=actor['root'].attachNewNode('nameplate')
        actor['label']=marker
        marker.setPos(0,0,1.98);marker.setBillboardPointEye()
        font=self.base.hud.font(22,True)
        text=font.render(name,True,color)
        surface=pg.Surface((text.get_width()+24,38),pg.SRCALPHA)
        pg.draw.rect(surface,(13,24,36,215),surface.get_rect(),border_radius=8)
        surface.blit(text,text.get_rect(center=surface.get_rect().center))
        half_width=surface.get_width()/210
        cm=CardMaker('player name');cm.setFrame(-half_width,half_width,0,.24)
        label=marker.attachNewNode(cm.generate())
        label.setTexture(texture_from_surface(surface,'city nameplate'),1)
        label.setTransparency(TransparencyAttrib.MAlpha);label.setDepthWrite(False);label.setLightOff()

    def make_person(self,key,index,is_player=False,is_misha=False):
        root=self.root.attachNewNode('citizen-'+str(key))
        imported=self.assets.load(root,'player' if is_player else ('misha' if is_misha else 'npcs'),index,height=1.75)
        if imported:
            return dict(root=root,model=imported,phase=0,arms=[],legs=[])
        # Rounded civilian placeholder, replaced automatically when a model exists.
        skins=((.77,.55,.4,1),(.5,.32,.22,1),(.92,.73,.56,1))
        shirts=((.24,.55,.61,1),(.78,.36,.31,1),(.82,.72,.4,1),(.48,.4,.64,1),(.4,.57,.4,1))
        skin=skins[index%3];shirt=shirts[index%5];legs=[];arms=[]
        hand=None
        def oval(parent,pos,scale,color):
            n=self.smooth.copyTo(parent);n.setPos(*pos);n.setScale(*scale);n.setColor(*color);return n
        oval(root,(0,0,1.06),(.23,.15,.34),shirt)
        oval(root,(0,0,.78),(.2,.14,.16),(.16,.2,.26,1))
        oval(root,(0,0,1.58),(.135,.13,.17),skin)
        oval(root,(0,-.025,1.69),(.14,.13,.08),(.16,.12,.09,1))
        oval(root,(0,.13,1.59),(.035,.04,.038),skin)
        for side in (-1,1):
            oval(root,(side*.05,.122,1.62),(.012,.012,.014),(.12,.15,.16,1))
            arm=root.attachNewNode('arm');arm.setPos(side*.245,0,1.27)
            oval(arm,(0,0,-.13),(.065,.07,.19),shirt)
            oval(arm,(0,0,-.36),(.05,.055,.14),skin);arms.append(arm)
            if is_player and side==1:
                hand=arm.attachNewNode('right hand')
                hand.setPos(0,0,-.48)
                oval(hand,(0,0,-.014),(.048,.048,.062),skin)
            leg=root.attachNewNode('leg');leg.setPos(side*.1,0,.77)
            oval(leg,(0,0,-.3),(.078,.085,.34),(.16,.2,.26,1))
            oval(leg,(0,.045,-.7),(.085,.17,.07),(.18,.17,.17,1));legs.append(leg)
        shadow=self.shapes.add(root,shape='cylinder',pos=(0,0,.01),scale=(.27,.23,.008),color=(.18,.2,.17,.3))
        shadow.setTransparency(TransparencyAttrib.MAlpha)
        return dict(root=root,model=None,phase=0,arms=arms,legs=legs,hand=hand)

    def update(self,state,dt):
        if self.layout is None:self.build(state)
        self.time+=dt
        self.dealer['label'].show() if state['dealer']['near'] else self.dealer['label'].hide()
        self.vehicles.update(state,dt)
        update_projectile_models(self.shapes,self.root,self.shots,state['projectiles'])
        fired={event['owner']:event for event in state['events'] if event['kind']=='shot'}
        people=[(('player',p['index']),p) for p in state['players'] if p['alive']]
        people.extend((('npc',p['index']),p) for p in state['npcs'])
        present={key for key,_ in people}
        for key in self.people.keys()-present:
            actor=self.people.pop(key)
            if actor['model']:actor['model'].cleanup()
            actor['root'].removeNode()
        for key,p in people:
            is_player=key[0]=='player'
            mine=is_player and p['index']==state['you']
            if key not in self.people:self.people[key]=self.make_person(key,p['index'],is_player,p.get('model')=='misha')
            actor=self.people[key];root=actor['root']
            if is_player and not mine:self.nameplate(actor,p['name'],PLAYER_COLORS[p['index']])
            if p.get('model')=='misha':self.nameplate(actor,p['name'],(210,255,160))
            x,y=self.base.hud.positions.get(p['index'],(p['x'],p['y'])) if is_player else (p['x'],p['y'])
            z=self.base.hud.heights.get(p['index'],p.get('z',0)/SCALE) if is_player else 0
            root.setPos(*position(x,y,z));root.setH(-90-math.degrees(p['angle']))
            distance=(root.getPos(self.base.render)-self.base.camera.getPos(self.base.render)).length()
            root.show() if (distance<65 and not (mine and distance<1)) else root.hide()
            moving=p.get('moving',False) and not (mine and self.base.hud.paused)
            actor['phase']+=dt*(13 if p.get('sprinting') else 7)
            driving=p.get('driving')
            if actor['model']:actor['model'].animate(moving,p.get('sprinting',False),state='drive' if driving is not None else ('talk' if p.get('talking',0)>0 else None))
            else:
                for i,leg in enumerate(actor['legs']):leg.setP(math.sin(actor['phase']+i*math.pi)*24 if moving else 0)
                for i,arm in enumerate(actor['arms']):arm.setP(-math.sin(actor['phase']+i*math.pi)*21 if moving else 0)
            if driving is not None:
                vehicle=self.vehicles.cars[driving]['root']
                root.setPos(vehicle.getPos(self.base.render)+vehicle.getQuat(self.base.render).xform(Vec3(-.62,-.35,.12)))
                root.setH(vehicle.getH(self.base.render))
                for leg in actor['legs']:leg.setP(-75)
                for arm in actor['arms']:arm.setP(65)
            if is_player and p['armed'] and 'pistol' not in actor:
                actor['pistol']=CityPistol(self.shapes,actor)
            if 'pistol' in actor:
                actor['pistol'].update(actor,p['weapon_visible'] and distance<65,p['aim'],p['pitch'],
                                       fired.get(p['index']),state['time'],dt)
        wanted={a['index'] for a in state.get('animals',[])}
        for key,model in self.animals.items():
            if model and key not in wanted:model.root.hide()
        for animal in state.get('animals',[]):
            key=animal['index']
            if key not in self.animals:self.animals[key]=self.assets.load(self.root,'animals',key)
            model=self.animals[key]
            if not model:continue
            if animal.get('pose')=='seated':
                car=self.vehicles.cars[animal['vehicle']]['root']
                model.root.reparentTo(car)
                model.root.setPos(.62,-.15,1.05);model.root.setHpr(0,58,0);model.root.setScale(.68)
                if model.playing is not None:
                    model.actor.stop();model.actor.pose('GltfAnimation 0',0);model.actor.update(force=True);model.playing=None
                model.root.show()
                continue
            model.root.reparentTo(self.root);model.root.setScale(1);model.root.setP(0)
            model.root.setPos(*position(animal['x'],animal['y']))
            model.root.setH(-90-math.degrees(animal['angle']))
            model.animate(animal['moving'],animal.get('running',False))
            distance=(model.root.getPos(self.base.render)-self.base.camera.getPos(self.base.render)).length()
            model.root.show() if distance<75 else model.root.hide()

    def close(self):
        if self.dealer and self.dealer['model']:self.dealer['model'].cleanup()
        for person in self.people.values():
            if person['model']:person['model'].cleanup()
        for model in self.models:model.cleanup()
        for animal in self.animals.values():
            if animal:animal.cleanup()
        self.root.removeNode()

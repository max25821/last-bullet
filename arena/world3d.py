"""Procedural outpost, animated survivors, loot cards, and projectiles."""

import math
import random
import time

import pygame as pg
from panda3d.core import (CardMaker, LineSegs, NodePath, Texture, TextureStage,
                         TransparencyAttrib)

from .cards import CARDS
from .expansion import AIRDROP_DESCENT
from .engine import WORLD_H,WORLD_W,wall_height
from .geometry3d import Shapes, mesh
from . import terrain
from .ui import PLAYER_COLORS

SCALE=100.0


def position(x,y,z=0):
    return ((x-WORLD_W/2)/SCALE,(WORLD_H/2-y)/SCALE,z)


def surface_patches(left, top, right, bottom):
    """Subtract ramp openings from a surface, including the pump hall floor."""
    patches = [(left,top,right,bottom)]
    for x1,y1,x2,y2 in terrain.RAMP_OPENINGS:
        remaining = []
        for l,t,r,b in patches:
            a,c = max(l,x1),min(r,x2)
            n,s = max(t,y1),min(b,y2)
            if a>=c or n>=s:
                remaining.append((l,t,r,b))
            else:
                remaining.extend(rect for rect in ((l,t,r,n),(l,s,r,b),(l,n,a,s),(c,n,r,s))
                                 if rect[0]<rect[2] and rect[1]<rect[3])
        patches = remaining
    return patches


def rgba(color,alpha=1):
    return tuple(c/255 for c in color[:3])+(alpha,)


def texture_from_surface(surface,name='texture'):
    texture=Texture(name)
    texture.setup2dTexture(surface.get_width(),surface.get_height(),Texture.TUnsignedByte,Texture.FRgba8)
    texture.setRamImageAs(pg.image.tobytes(surface,'RGBA',True),'RGBA')
    texture.setMinfilter(Texture.FTLinear)
    texture.setMagfilter(Texture.FTLinear)
    return texture


def update_projectile_models(shapes,root,nodes,projectiles):
    wanted={shot['id'] for shot in projectiles}
    for key in list(nodes):
        if key not in wanted:nodes.pop(key).removeNode()
    for shot in projectiles:
        if shot['id'] not in nodes:
            grenade=shot['kind'] in ('grenade','frag','slime','fridge','ball') and not shot.get('fragment')
            node=shapes.add(root,shape='sphere' if grenade else 'box',
                            scale=(.075,.075,.075) if grenade else (.025,.4,.025),
                            color=(1,.86,.5,1) if shot.get('basic') else rgba(CARDS[shot['kind']].color))
            node.setLightOff()
            nodes[shot['id']]=node
        node=nodes[shot['id']]
        node.setPos(*position(shot['x'],shot['y'],shot.get('z',126)/SCALE))
        node.setH(-90-math.degrees(math.atan2(shot['vy'],shot['vx'])))
        node.setP(math.degrees(math.atan2(shot.get('vz',0),max(1,math.hypot(shot['vx'],shot['vy'])))))


class World:
    def __init__(self,base,hud):
        self.base,self.hud=base,hud
        self.shapes=Shapes()
        self.root=base.render.attachNewNode('battle-royale')
        self.static=self.root.attachNewNode('outpost')
        self.dynamic=self.root.attachNewNode('survivors-and-loot')
        self.actors,self.loot,self.shots={}, {}, {}
        self.effects={};self.chests={};self.fields={}
        self.chest_connection = hud.connection_token
        self.layout=None
        self.time=0
        self.floor=None
        self.card_textures={}
        self.zone=self.shapes.zone_wall.copyTo(self.dynamic)
        self.zone.setTwoSided(True)
        self.zone.setColor(.98,.29,.34,.13)
        self.zone.setTransparency(TransparencyAttrib.MAlpha)
        self.zone.setDepthWrite(False)
        self.zone.setLightOff()
        self.zone_ring=self.shapes.make_ring(128,inner=.995).copyTo(self.dynamic)
        self.zone_ring.setColor(1,.36,.34,1)
        self.zone_ring.setLightOff()
        self.zone_ring.setZ(.035)
        self.target=self.shapes.ring.copyTo(self.dynamic)
        self.target.setColor(.86,1,.53,1)
        self.target.setLightOff()
        self.target.setScale(.2)
        self.target.hide()

    def card_texture(self,instance):
        kind,power=instance['kind'],instance['power']
        key=(kind,power)
        if key not in self.card_textures:
            card=CARDS[kind]
            surface=pg.Surface((128,180),pg.SRCALPHA)
            surface.fill((25,35,43,255))
            pg.draw.rect(surface,card.color,(3,3,122,174),5,border_radius=9)
            self.hud.icon(surface,kind,(64,79),28,card.color,5)
            text=self.hud.font(12,True).render(card.name,True,card.color)
            surface.blit(text,text.get_rect(center=(64,145)))
            value=self.hud.font(23,True).render(str(power),True,(240,245,230))
            surface.blit(value,(88,12))
            self.card_textures[key]=texture_from_surface(surface,f'card-{kind}-{power}')
        return self.card_textures[key]

    def floor_texture(self):
        rng=random.Random(640)
        image=pg.Surface((256,256),pg.SRCALPHA)
        image.fill((100,148,84,255))
        for _ in range(2600):
            shade=rng.randrange(82,117)
            x,y=rng.randrange(256),rng.randrange(256)
            pg.draw.line(image,(shade,shade+40,shade-15),(x,y),(x+rng.randrange(1,4),y),1)
        texture=texture_from_surface(image,'grass')
        texture.setWrapU(Texture.WMRepeat)
        texture.setWrapV(Texture.WMRepeat)
        return texture

    def build(self,state):
        self.static.removeNode()
        self.static=self.root.attachNewNode('outpost')
        map_w,map_h=state.get('world_size',(WORLD_W,WORLD_H));cx,cy,_=position(map_w/2,map_h/2)
        has_tunnel = state.get('arena_layout') == terrain.LAYOUT
        grass = self.floor_texture()
        for margin,z,thickness,color in ((3000,-.25,.25,(.32,.47,.26,1)),(0,-.09,.16,(1,1,1,1))):
            bounds = (-margin,-margin,map_w+margin,map_h+margin)
            for left,top,right,bottom in surface_patches(*bounds) if has_tunnel else [bounds]:
                w,h = (right-left)/SCALE,(bottom-top)/SCALE
                tile = self.shapes.add(self.static,pos=position((left+right)/2,(top+bottom)/2,z),
                                       scale=(w,h,thickness),color=color)
                if margin == 0:
                    tile.setTexture(grass,1)
                    tile.setTexScale(TextureStage.getDefault(),w,h)
        center_x,center_y = cx,cy
        if has_tunnel:
            for x,y,w,h in terrain.ROADS:
                self.shapes.add(self.static,pos=position(x+w/2,y+h/2,.006),
                                scale=(w/SCALE,h/SCALE,.012),color=(.42,.39,.33,1))
            self.build_rivers()
            for tunnel in terrain.TUNNELS:
                self.build_tunnel(tunnel)
        heights = state.get('wall_heights', ())
        for index,(x,y,w,h) in enumerate(state['walls']):
            cx,cy,_=position(x+w/2,y+h/2)
            width,depth=w/SCALE,h/SCALE
            height=(heights[index] if heights else wall_height(index))/SCALE
            rect = (x,y,w,h)
            if has_tunnel and rect in terrain.STATION_WALLS:
                self.build_station_part(rect,cx,cy,width,depth,height)
                continue
            if rect in terrain.ROOFS or rect in terrain.CHAPELS or rect == terrain.BELL_TOWER:
                self.build_landmark(rect,cx,cy,width,depth,height)
                continue
            if rect in terrain.CATHEDRAL or (heights and heights[index] < 280):
                self.shapes.add(self.static,pos=(cx,cy,height/2),scale=(width,depth,height),color=(.25,.35,.37,1))
                self.shapes.add(self.static,pos=(cx,cy,height-.04),scale=(width,depth,.08),color=(.60,.55,.42,1))
                for side in (-1,1):
                    self.shapes.add(self.static,pos=(cx+side*(width/2-.09),cy,height+.005),
                                    scale=(.14,depth-.08,.01),color=(1,.72,.18,1))
                continue
            self.build_house(rect,height,index)
        # Perimeter is precisely outside the playable rectangle.
        for x in (position(0,0)[0]-.08,position(map_w,0)[0]+.08):
            self.shapes.add(self.static,pos=(x,center_y,1.75),scale=(.12,map_h/SCALE+.2,3.5),color=(.36,.4,.37,1))
        for y in (position(0,map_h)[1]-.08,position(0,0)[1]+.08):
            self.shapes.add(self.static,pos=(center_x,y,1.75),scale=(map_w/SCALE+.2,.12,3.5),color=(.36,.4,.37,1))
        rng=random.Random(881)
        for _ in range(34):
            angle=rng.uniform(0,math.tau)
            x,y=math.cos(angle)*rng.uniform(44,62),math.sin(angle)*rng.uniform(34,48)
            if abs(x)<map_w/200+7 and abs(y)<map_h/200+7:x=math.copysign(map_w/200+11,x)
            x+=center_x;y+=center_y
            self.shapes.add(self.static,shape='sphere',pos=(x,y,-.4),scale=(rng.uniform(3,7),rng.uniform(3,7),rng.uniform(2,6)),color=(.32,.49,.29,1))
        for side in (-1,1):
            for n in range(12):
                x=center_x+side*(map_w/200+5+rng.uniform(0,4));y=center_y+rng.uniform(-map_h/200,map_h/200)
                self.shapes.add(self.static,shape='cylinder',pos=(x,y,0),scale=(.18,.18,2.2),color=(.37,.27,.17,1))
                self.shapes.add(self.static,shape='sphere',pos=(x,y,3.1),scale=(1.25,1.15,1.65),color=(.23,.46,.24,1))
        self.static.flattenStrong()
        self.layout=tuple(tuple(w) for w in state['walls'])

    def build_house(self,rect,height,index):
        x,y,w,h = rect
        cx,cy = x+w/2,y+h/2
        # The local front of each house faces -Y. Turn it towards its street.
        def to_road(road):
            rx,ry,rw,rh = road
            return max(rx,min(cx,rx+rw))-cx,max(ry,min(cy,ry+rh))-cy
        dx,dy = min(map(to_road,terrain.ROADS),key=lambda d: math.hypot(*d))
        east_west = abs(dx)>abs(dy)
        heading = (90 if dx>0 else -90) if east_west else (0 if dy>0 else 180)
        width,depth = (h/SCALE,w/SCALE) if east_west else (w/SCALE,h/SCALE)
        house = self.static.attachNewNode('street-house')
        house.setPos(*position(cx,cy))
        house.setH(heading)
        plaster = ((.74,.61,.43,1),(.56,.64,.60,1),(.75,.51,.36,1),(.64,.66,.68,1))
        roof = ((.43,.24,.17,1),(.26,.32,.34,1))
        body = height-.14
        self.shapes.add(house,pos=(0,0,body/2),scale=(width,depth,body),color=plaster[index%4])
        self.shapes.add(house,pos=(0,0,height-.07),scale=(width+.04,depth+.04,.14),color=roof[index%2])
        front = -depth/2
        self.shapes.add(house,pos=(0,front-.01,.96),scale=(.75,.04,1.92),color=(.29,.21,.15,1))
        self.shapes.add(house,pos=(0,front-.09,2.0),scale=(1.03,.22,.11),color=roof[index%2])
        for side in (-1,1):
            wx = side*width*.32
            self.shapes.add(house,pos=(wx,front-.015,1.53),scale=(.69,.04,.84),color=(.22,.34,.38,1))
            self.shapes.add(house,pos=(wx,front-.035,1.10),scale=(.79,.09,.07),color=(.85,.78,.62,1))

    def build_rivers(self):
        for tile in terrain.RIVER_TILES:
            water = mesh('river',[position(x,y,.035) for x,y in tile],[(0,1,2,3)])
            water.reparentTo(self.static)
            water.setTwoSided(True)
            water.setLightOff()
            water.setColor(.13,.49,.63,1)
        for x,y,w,h in terrain.BRIDGES:
            cx,cy,_ = position(x+w/2,y+h/2)
            width,depth = w/SCALE,h/SCALE
            self.shapes.add(self.static,pos=(cx,cy,.04),scale=(width,depth,.08),color=(.52,.32,.16,1))
            horizontal = w>h
            count = math.ceil(max(width,depth)/.55)
            for i in range(1,count):
                offset = i/count-.5
                px = cx+width*offset if horizontal else cx
                py = cy if horizontal else cy+depth*offset
                size = (.025,depth,.01) if horizontal else (width,.025,.01)
                self.shapes.add(self.static,pos=(px,py,.082),scale=size,color=(.27,.17,.10,1))

    def build_tunnel(self,tunnel):
        width = tunnel.half_width
        def face(name,vertices,color):
            node = mesh(name,[position(px,py,z/SCALE) for px,py,z in vertices],[(0,1,2,3)])
            node.reparentTo(self.static)
            node.setTwoSided(True)
            node.setColor(*color,1)
        for (xa,a),(xb,b) in zip(tunnel.path,tunnel.path[1:]):
            za,zb = tunnel.bed(a),tunnel.bed(b)
            footprint = [(xa-width,a),(xb-width,b),(xb+width,b),(xa+width,a)]
            face('passage-floor',[(px,py,tunnel.bed(py)) for px,py in footprint],(.53,.49,.40))
            if tunnel.covered((a+b)/2):
                face('passage-ceiling',[(px,py,terrain.TUNNEL_CEILING) for px,py in footprint],(.36,.40,.39))
            for offset in (-width,width):
                if tunnel.pocket and offset == width and a == terrain.POCKET_NORTH:
                    continue
                ax,bx = xa+offset,xb+offset
                face('retaining-wall',[(ax,a,za),(bx,b,zb),(bx,b,0),(ax,a,0)],(.39,.42,.41))
        ceiling = terrain.TUNNEL_CEILING
        for px,py in (tunnel.path[1],tunnel.path[-2]):
            face('portal-lintel',[(px-width,py,0),(px+width,py,0),
                                  (px+width,py,ceiling),(px-width,py,ceiling)],(.36,.40,.39))
        for y in range(tunnel.north+100,tunnel.south,210):
            for sign in (-1,1):
                if tunnel.pocket and sign==1 and terrain.POCKET_NORTH<y<terrain.POCKET_SOUTH:
                    continue
                lamp_x = tunnel.center_x(y)+sign*(width-5)
                color = (1,.76,.35,1) if tunnel.pocket else (.40,.92,.86,1)
                self.shapes.add(self.static,pos=position(lamp_x,y,tunnel.bed(y)/SCALE+1.1),
                                scale=(.09,.22,.12),color=color).setLightOff()
        if not tunnel.pocket:
            # Flush tread markings on the sloped concrete at each end.
            for l,a,r,b in tunnel.ramps:
                for y in range(a+25,b,30):
                    face('tread',[(px,py,tunnel.bed(py)+1) for px,py in
                         ((l+5,y),(l+5,y+4),(r-5,y+4),(r-5,y))],(.71,.66,.48))
            return
        right,end = terrain.POCKET_MOUTH,terrain.POCKET_END
        top,bottom = terrain.POCKET_NORTH,terrain.POCKET_SOUTH
        floor = terrain.TUNNEL_BOTTOM
        corners = [(right,top),(end,top),(end,bottom),(right,bottom)]
        face('alcove-floor',[(px,py,floor) for px,py in corners],(.51,.46,.39))
        face('alcove-ceiling',[(px,py,ceiling) for px,py in corners],(.36,.40,.39))
        for (ax,ay),(bx,by) in zip(corners,corners[1:]):
            face('alcove-wall',[(ax,ay,floor),(bx,by,floor),(bx,by,ceiling),(ax,ay,ceiling)],(.40,.39,.35))
        self.shapes.add(self.static,pos=position(end-6,terrain.POCKET_Y,floor/SCALE+1.55),
                        scale=(.10,.44,.14),color=(1,.76,.35,1)).setLightOff()

    def build_station_part(self,rect,cx,cy,width,depth,height):
        add = self.shapes.add
        steel = (.20,.35,.37,1)
        brass = (.92,.62,.20,1)
        if rect == terrain.STATION_ROOF:
            base = terrain.STATION_CEILING/SCALE
            x,y,w,h = rect
            for l,t,r,b in surface_patches(x,y,x+w,y+h):
                add(self.static,pos=position((l+r)/2,(t+b)/2,.012),
                    scale=((r-l)/SCALE,(b-t)/SCALE,.024),color=(.42,.44,.40,1))
            add(self.static,pos=(cx,cy,(height+base)/2),scale=(width,depth,height-base),color=steel)
            # Standing seams repeat along the sheet-metal roof.
            for i in range(1,10):
                add(self.static,pos=(cx+width*(i/10-.5),cy,height+.025),
                    scale=(.05,depth,.05),color=(.31,.47,.47,1))
            return
        if rect == terrain.STATION_PUMP:
            add(self.static,pos=(cx,cy,.16),scale=(width,depth,.32),color=(.32,.35,.34,1))
            add(self.static,shape='cylinder',pos=(cx,cy+depth/2,.84),hpr=(0,90,0),
                scale=(.6,.6,depth),color=steel)
            for offset in (-.43,.43):
                add(self.static,shape='cylinder',pos=(cx,cy+offset,.84),hpr=(0,90,0),
                    scale=(.62,.62,.10),color=brass)
            return
        color = (.43,.50,.49,1) if rect in terrain.STATION_COVER else (.72,.72,.60,1)
        add(self.static,pos=(cx,cy,height/2),scale=(width,depth,height),color=color)
        add(self.static,pos=(cx,cy,height-.12),scale=(width+.02,depth+.02,.14),color=steel)
        if rect == terrain.STATION_SILL:
            add(self.static,pos=(cx,cy,height+.015),scale=(width,depth+.04,.03),color=brass)
        if rect == (12120,1980,40,620):
            # Intake pipes on the outside wall identify the building from the river.
            pipe_x = cx-width/2-.08
            for offset in (-1.6,-.9):
                add(self.static,shape='cylinder',pos=(pipe_x,cy+offset,0),
                    scale=(.15,.15,2.1),color=steel)
                for z in (.35,1.85):
                    add(self.static,shape='cylinder',pos=(pipe_x,cy+offset,z),
                        scale=(.18,.18,.09),color=brass)

    def build_landmark(self,rect,cx,cy,width,depth,height):
        cathedral = rect in (terrain.CATHEDRAL[-1],terrain.BELL_TOWER) or rect in terrain.CHAPELS
        stone = (.67,.60,.52,1) if cathedral else (.46,.46,.54,1)
        self.shapes.add(self.static,pos=(cx,cy,height/2),scale=(width,depth,height),color=stone)
        for z in (.3,height-.16):
            self.shapes.add(self.static,pos=(cx,cy,z),scale=(width+.10,depth+.10,.20),color=(.35,.35,.40,1))
        # Recessed windows and a rose window dress the facade below the playable roof.
        for side in (-1,1):
            face = cy+side*(depth/2+.02)
            for dx in (-.31,0,.31):
                wx = cx+dx*width
                self.shapes.add(self.static,pos=(wx,face,height*.53),scale=(width*.09,.045,height*.33),color=(.14,.22,.28,1))
                self.shapes.add(self.static,shape='sphere',pos=(wx,face,height*.69),scale=(width*.045,.026,width*.06),color=(.14,.22,.28,1))
            if cathedral:
                self.shapes.add(self.static,shape='sphere',pos=(cx,face+side*.025,height*.78),scale=(width*.08,.035,width*.08),color=(.55,.65,.79,1))
        if rect == terrain.BELL_TOWER:
            spire = mesh('steeple',[(-1.3,-1.5,0),(1.3,-1.5,0),(1.3,1.5,0),(-1.3,1.5,0),(0,0,2.4)],
                         [(0,1,4),(1,2,4),(2,3,4),(3,0,4)])
            spire.reparentTo(self.static)
            spire.setPos(cx,cy,height)
            spire.setColor(.20,.29,.32,1)

    def make_actor(self,index,name):
        color=rgba(PLAYER_COLORS[index])
        root=self.dynamic.attachNewNode('survivor-'+str(index))
        root.setScale(1.8)
        body=root.attachNewNode('body')
        # Low-poly armored explorer with a helmet, visor, and backpack.
        self.shapes.add(body,pos=(0,0,.49),scale=(.32,.22,.34),color=(.17,.23,.25,1))
        self.shapes.add(body,pos=(0,.125,.51),scale=(.29,.04,.23),color=color)
        self.shapes.add(body,pos=(0,-.15,.49),scale=(.24,.14,.3),color=(.27,.3,.26,1))
        self.shapes.add(body,shape='cylinder',pos=(0,0,.66),scale=(.055,.055,.1),color=(.13,.19,.21,1))
        self.shapes.add(body,shape='sphere',pos=(0,0,.85),scale=(.105,.11,.11),color=color)
        self.shapes.add(body,pos=(0,.107,.85),scale=(.18,.045,.065),color=(.08,.14,.18,1))
        self.shapes.add(body,pos=(0,.132,.845),scale=(.13,.015,.016),color=(.7,.89,.94,1))
        arms=[]
        legs=[]
        for side in (-1,1):
            arm=body.attachNewNode('arm')
            arm.setPos(side*.22,0,.7)
            self.shapes.add(arm,shape='cylinder',pos=(0,0,-.25),scale=(.065,.07,.26),color=(.23,.28,.27,1))
            self.shapes.add(arm,pos=(0,.025,-.25),scale=(.11,.13,.1),color=color)
            arms.append(arm)
            leg=root.attachNewNode('leg')
            leg.setPos(side*.095,0,.35)
            self.shapes.add(leg,shape='cylinder',pos=(0,0,-.27),scale=(.07,.075,.27),color=(.18,.24,.25,1))
            self.shapes.add(leg,pos=(0,.04,-.29),scale=(.15,.24,.1),color=(.12,.16,.18,1))
            legs.append(leg)
        shadow=self.shapes.add(root,shape='cylinder',pos=(0,0,.012),scale=(.25,.21,.008),color=(.08,.11,.12,.3))
        shadow.setTransparency(TransparencyAttrib.MAlpha)
        shadow.setLightOff()
        weapon=body.attachNewNode('one-shot-weapon')
        self.shapes.add(weapon,pos=(.2,.24,.7),scale=(.08,.35,.075),color=(.18,.21,.22,1))
        self.shapes.add(weapon,pos=(.2,.43,.7),scale=(.045,.16,.045),color=(.55,.58,.5,1))
        self.shapes.add(weapon,pos=(.2,.2,.61),scale=(.065,.09,.15),color=(.13,.17,.19,1))
        weapon.hide()
        grenade=body.attachNewNode('grenade-in-hand')
        self.shapes.add(grenade,shape='sphere',pos=(.2,.26,.64),scale=(.07,.07,.08),color=(.28,.38,.23,1))
        grenade.hide()
        ring=self.shapes.add(root,shape='ring',pos=(0,0,.025),scale=(.3,.3,1),color=color)
        ring.setLightOff()
        marker=root.attachNewNode('name')
        marker.setPos(0,0,1.15)
        marker.setBillboardPointEye()
        cm=CardMaker('name-card')
        cm.setFrame(-.53,.53,0,.17)
        label=marker.attachNewNode(cm.generate())
        label.setLightOff()
        label.setTransparency(TransparencyAttrib.MAlpha)
        label.setDepthWrite(False)
        actor=dict(root=root,body=body,legs=legs,arms=arms,weapon=weapon,grenade=grenade,ring=ring,shadow=shadow,
                   label=label,name=None,last=None,phase=0)
        self.rename_actor(actor,name,index)
        return actor

    def rename_actor(self,actor,name,index):
        surface=pg.Surface((256,42),pg.SRCALPHA)
        pg.draw.rect(surface,(12,20,26,195),(0,0,256,42),border_radius=8)
        label=self.hud.font(22,True).render(name[:20],True,PLAYER_COLORS[index])
        surface.blit(label,label.get_rect(center=(128,21)))
        actor['label'].setTexture(texture_from_surface(surface,'name-'+str(index)),1)
        actor['name']=name

    def make_loot(self,item):
        root=self.dynamic.attachNewNode('loot-'+str(item['id']))
        color=rgba(CARDS[item['kind']].color)
        self.shapes.add(root,shape='ring',pos=(0,0,.028),scale=(.18,.18,1),color=color).setLightOff()
        holder=root.attachNewNode('floating-card')
        holder.setZ(.32)
        holder.setBillboardAxis()
        cm=CardMaker('collectible-card')
        cm.setFrame(-.13,.13,-.18,.18)
        card=holder.attachNewNode(cm.generate())
        card.setTexture(self.card_texture(item),1)
        card.setLightOff()
        card.setTwoSided(True)
        self.shapes.add(root,pos=(0,0,.07),scale=(.28,.22,.13),color=(.2,.26,.25,1))
        root.setPos(*position(item['x'],item['y']))
        root.setPythonTag('card-value',(item['kind'],item['power']))
        return root,holder

    def update(self,state,dt,aim=None):
        layout=tuple(tuple(w) for w in state['walls'])
        if layout!=self.layout:
            self.build(state)
        self.time+=dt
        zone=state['zone']
        x,y,_=position(zone['x'],zone['y'])
        radius=zone['radius']/SCALE
        self.zone.setPos(x,y,.03)
        self.zone.setScale(radius,radius,4)
        self.zone_ring.setPos(x,y,.038)
        self.zone_ring.setScale(radius,radius,1)
        for player in state['players']:
            index=player['index']
            if not player.get('active',True):
                if index in self.actors:self.actors[index]['root'].hide()
                continue
            if index not in self.actors:
                self.actors[index]=self.make_actor(index,player['name'])
            actor=self.actors[index]
            if actor['name']!=player['name']:
                self.rename_actor(actor,player['name'],index)
            px,py=self.hud.positions.get(index,(player['x'],player['y']))
            root=actor['root']
            z=getattr(self.hud,'heights',{}).get(index,player.get('z',0)/SCALE)
            root.setPos(*position(px,py,z))
            if not player['alive']:
                root.hide()
                continue
            root.show()
            root.setH(-90-math.degrees(player['angle']))
            last=actor['last'] or (px,py)
            moving=math.hypot(px-last[0],py-last[1])>dt*15 and player['duel'] is None
            actor['last']=(px,py)
            actor['phase']+=dt*(14 if player.get('sprinting') or player.get('haste',0)>0 else 9)
            phase=actor['phase']
            for i,leg in enumerate(actor['legs']):
                leg.setP(math.sin(phase+i*math.pi)*24 if moving else 0)
            for i,arm in enumerate(actor['arms']):
                arm.setP(-math.sin(phase+i*math.pi)*18 if moving else -12)
            actor['body'].setZ(abs(math.sin(phase))*.024 if moving else 0)
            actor['body'].setP(-9 if player.get('sprinting') else 0)
            if not player.get('grounded',True):
                for i,leg in enumerate(actor['legs']):leg.setP(-25 if i==0 else 18)
            actor['shadow'].setZ(.012 if player.get('grounded',True) else .012-z/1.8)
            actor['ring'].setScale(.36 if player['duel'] is not None else .27)
            actor['ring'].setColor((1,.76,.36,1) if player['duel'] is not None else rgba(PLAYER_COLORS[index]))
            firing=any(shot['owner']==index for shot in state.get('projectiles',[]))
            armed=self.hud.armed_card() if index==state['you'] else None
            rifle=bool(armed and armed['kind']=='rifle') or any(s['owner']==index and s['kind']=='rifle' for s in state.get('projectiles',[]))
            grenade=bool(armed and armed['kind'] in ('grenade','slime','fridge','ball'))
            actor['weapon'].show() if rifle else actor['weapon'].hide()
            actor['grenade'].show() if grenade else actor['grenade'].hide()
            if rifle or grenade:
                for arm in actor['arms']:arm.setP(75)
            if index==state['you']:
                actor['label'].hide()
                actor['ring'].hide()
            else:
                actor['label'].show()
                actor['ring'].show() if player['duel'] is not None else actor['ring'].hide()
            hit=any(e['kind']=='hit' and e['owner']==index and time.monotonic()-e['born']<.15 for e in self.hud.effects)
            root.setColorScale(1.5,.5,.45,1) if hit else root.setColorScale(1,1,1,1)
        self.update_expansion(state)
        wanted={p['id'] for p in state['loot']}
        for key in list(self.loot):
            if key not in wanted:
                self.loot.pop(key)[0].removeNode()
        for item in state['loot']:
            existing = self.loot.get(item['id'])
            if existing and existing[0].getPythonTag('card-value') != (item['kind'],item['power']):
                self.loot.pop(item['id'])[0].removeNode()
            if item['id'] not in self.loot:self.loot[item['id']]=self.make_loot(item)
            node,holder=self.loot[item['id']]
            node.setPos(*position(item['x'],item['y'],item.get('z',0)/SCALE))
            viewer=state['players'][state['you']]
            near=(item['x']-viewer['x'])**2+(item['y']-viewer['y'])**2<2200**2
            node.show() if near else node.hide()
            holder.setZ(.34+math.sin(self.time*2.6+item['id'])*.045)
        update_projectile_models(self.shapes,self.dynamic,self.shots,state.get('projectiles',[]))
        if aim and self.hud.aiming:
            self.target.show()
            self.target.setPos(*position(aim[0],aim[1],.045))
        else:self.target.hide()
        effects={e['id']:e for e in self.hud.effects if e['kind'] in ('blast','card','death','escape')}
        for key in list(self.effects):
            if key not in effects:self.effects.pop(key).removeNode()
        for key,effect in effects.items():
            age=time.monotonic()-effect['born']
            if key not in self.effects:
                node=self.shapes.ring.copyTo(self.dynamic)
                node.setLightOff()
                node.setTransparency(TransparencyAttrib.MAlpha)
                node.setDepthWrite(False)
                self.effects[key]=node
            node=self.effects[key]
            node.setPos(*position(effect['x'],effect['y'],.07))
            color=(1,.55,.21) if effect['kind']=='blast' else (.8,1,.5)
            if effect.get('card') in CARDS:color=rgba(CARDS[effect['card']].color)[:3]
            node.setColor(*color,max(0,1-age))
            node.setScale((.1+age*1.6) if effect['kind']=='blast' else (.2+age*.65))

    def close(self):
        self.root.removeNode()

    def update_expansion(self,state):
        # Container IDs belong to one server and may repeat after a reconnect.
        if self.chest_connection != self.hud.connection_token:
            for node,_ in self.loot.values():
                node.removeNode()
            self.loot.clear()
            for chest in self.chests.values():
                chest['root'].removeNode()
            self.chests.clear()
            self.chest_connection = self.hud.connection_token
        wanted={c['id'] for c in state.get('chests',[])}
        for key in list(self.chests):
            if key not in wanted:self.chests.pop(key)['root'].removeNode()
        for c in state.get('chests',[]):
            if c['id'] not in self.chests:
                root=self.dynamic.attachNewNode('loot-box-'+str(c['id']))
                self.shapes.add(root,pos=(0,0,.30),scale=(.95,.70,.60),color=(.40,.27,.13,1))
                for x in (-.30,.30):self.shapes.add(root,pos=(x,0,.31),scale=(.055,.73,.64),color=(.17,.22,.25,1))
                lid=root.attachNewNode('lid');lid.setPos(0,-.35,.61)
                self.shapes.add(lid,pos=(0,.35,.035),scale=(1.0,.74,.07),color=(.72,.51,.20,1))
                self.shapes.add(root,pos=(0,.36,.4),scale=(.15,.02,.16),color=(.95,.81,.37,1))
                chute = None
                if 'lands_at' in c:
                    root.setScale(1.5)
                    lid.setColorScale(1, .6, .35, 1)
                    chute = root.attachNewNode('parachute')
                    self.shapes.add(chute, shape='sphere', pos=(0,0,2.4),
                                    scale=(1.35,1.35,.42), color=(1,.25,.06,1))
                    cords = LineSegs()
                    cords.setColor(.92,.9,.8,1)
                    for x in (-1, 1):
                        for y in (-1, 1):
                            cords.moveTo(.43*x,.31*y,.65)
                            cords.drawTo(.9*x,.9*y,2.34)
                    chute.attachNewNode(cords.create())
                elif c.get('kind') == 'large':
                    root.setScale(2)
                    self.shapes.add(root, pos=(-.43,-.27,.87), scale=(.04,.04,1.7), color=(.35,.24,.14,1))
                    self.shapes.add(root, pos=(-.19,-.27,1.52), scale=(.48,.04,.32),
                                    color=(1,.76,.14,1)).setLightOff()
                else:
                    root.setScale(.7)
                self.chests[c['id']]=dict(root=root,lid=lid,chute=chute)
            a = self.chests[c['id']]
            remaining = max(0, c.get('lands_at', 0) - state['elapsed'])
            height = c.get('z', 0) / SCALE + 18 * remaining / AIRDROP_DESCENT
            a['root'].setPos(*position(c['x'], c['y'], height))
            if a['chute'] and remaining == 0:
                a['chute'].removeNode()
                a['chute'] = None
            a['lid'].setP(-48 if not c['count'] else 0)
        wanted={f['id'] for f in state.get('fields',[])}
        for key in list(self.fields):
            if key not in wanted:self.fields.pop(key).removeNode()
        colors={'mine':(.6,.27,.13,.8),'slime':(.43,.78,.21,.3),'fridge':(.4,.78,1,.3),'fire':(1,.32,.06,.55),'airstrike':(1,.2,.13,.55),'turret':(.44,.46,.54,1),'illusion':(.62,.4,.83,.6)}
        for f in state.get('fields',[]):
            kind=f['kind']
            if f['id'] not in self.fields:
                root=self.dynamic.attachNewNode('card-effect-'+kind);self.fields[f['id']]=root
                if kind in ('slime','fridge','fire','airstrike'):
                    node=self.shapes.add(root,shape='cylinder',pos=(0,0,.025),scale=(f['radius']/100,f['radius']/100,.015),color=colors[kind]);node.setTransparency(TransparencyAttrib.MAlpha);node.setDepthWrite(False);node.setLightOff()
                    if kind in ('fire','airstrike'):
                        for i in range(5):
                            a=i*math.tau/5
                            flame=self.shapes.add(root,shape='sphere',pos=(math.cos(a)*.5,math.sin(a)*.5,.45),scale=(.16,.16,.46),color=colors[kind]);flame.setTransparency(TransparencyAttrib.MAlpha);flame.setLightOff()
                elif kind=='trap':
                    for side in (-1,1):
                        self.shapes.add(root,pos=(side*.15,0,.06),scale=(.08,.44,.12),color=(.58,.46,.31,1))
                    self.shapes.add(root,pos=(0,0,.04),scale=(.3,.14,.08),color=(.33,.31,.26,1))
                elif kind=='mine':
                    self.shapes.add(root,shape='cylinder',pos=(0,0,.07),scale=(.22,.22,.12),color=(.18,.22,.16,1));self.shapes.add(root,shape='sphere',pos=(0,0,.15),scale=(.04,.04,.04),color=(1,.16,.08,1)).setLightOff()
                elif kind=='turret':
                    self.shapes.add(root,shape='cylinder',pos=(0,0,.25),scale=(.3,.3,.5),color=(.27,.32,.36,1));self.shapes.add(root,pos=(0,.22,.72),scale=(.24,.75,.20),color=(.47,.48,.54,1))
                elif kind=='illusion':
                    actor=self.make_actor(f['owner'],state['players'][f['owner']]['name']);actor['root'].reparentTo(root);actor['label'].hide()
                    root.setTransparency(TransparencyAttrib.MAlpha);root.setColorScale(.6,.6,1,.6)
            root=self.fields[f['id']];root.setPos(*position(f['x'],f['y'],f.get('z',0)/SCALE))
            if kind=='turret':
                choices=[p for p in state['players'] if p['alive'] and p['index']!=f['owner'] and p['duel'] is None]
                if choices:
                    p=min(choices,key=lambda p:math.hypot(p['x']-f['x'],p['y']-f['y']));root.setH(-90-math.degrees(math.atan2(p['y']-f['y'],p['x']-f['x'])))

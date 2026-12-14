"""Original open-top roadster model and readable passenger-seat fire effects."""
import math
from panda3d.core import NodePath,TextNode,TransparencyAttrib
from .geometry3d import mesh
from .world3d import position


def body_mesh():
    sections=[(-2.65,1.00,.42,.68),(-2.15,1.28,.32,.73),(-1.2,1.28,.3,.72),
              (1.2,1.22,.3,.72),(2.3,1.1,.4,.68),(2.65,.92,.5,.65)]
    vertices=[]
    for y,w,low,high in sections:
        vertices.extend([(-w*.88,y,low),(-w,y,low+.12),(-w,y,high-.08),(-w*.88,y,high),
                         (w*.88,y,high),(w,y,high-.08),(w,y,low+.12),(w*.88,y,low)])
    faces=[tuple(range(7,-1,-1)),tuple(range((len(sections)-1)*8,len(sections)*8))]
    for j in range(len(sections)-1):
        for i in range(8):faces.append((j*8+i,j*8+(i+1)%8,(j+1)*8+(i+1)%8,(j+1)*8+i))
    return mesh('roadster-bevelled-body',vertices,faces)


class VehicleRenderer:
    def __init__(self,city):
        self.city=city;self.shapes=city.shapes
        self.root=city.root.attachNewNode('cars');self.cars={};self.time=0

    def make_car(self,index,color):
        root=self.root.attachNewNode('roadster-'+str(index));paint=root.attachNewNode('paint')
        model=body_mesh();model.reparentTo(paint);model.setColor(*color,1)
        add=self.shapes.add
        # Bonnet and boot: the cabin remains genuinely open between them.
        hood=mesh('sloped-bonnet',[(-1.08,.85,.74),(1.08,.85,.74),(1.05,2.5,.67),(-1.05,2.5,.67),
                                   (-1.08,.85,1.06),(1.08,.85,1.06),(1.05,2.5,.87),(-1.05,2.5,.87)],
                  [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
        hood.reparentTo(paint);hood.setColor(*color,1)
        add(paint,pos=(0,-2.1,.83),scale=(2.22,1.0,.25),color=(*color,1))
        for side in (-1,1):
            add(paint,pos=(side*1.19,-.25,.95),scale=(.16,2.7,.48),color=(*color,1))
            add(root,pos=(side*1.2,-.3,1.19),scale=(.18,2.72,.07),color=(.08,.1,.11,1))
            add(root,pos=(side*1.29,.3,.98),scale=(.035,.32,.05),color=(.72,.77,.78,1))
            add(root,pos=(side*1.41,.8,1.18),scale=(.3,.24,.11),color=(.18,.2,.2,1))
        add(root,pos=(0,-.2,.72),scale=(2.2,2.6,.08),color=(.07,.085,.095,1))
        add(root,pos=(0,.52,.98),scale=(2.12,.36,.36),color=(.09,.11,.12,1))
        seats=[]
        for x in (-.62,.62):
            seat=root.attachNewNode('seat');seat.setX(x)
            add(seat,pos=(0,-.37,.85),scale=(.91,.95,.22),color=(.13,.15,.16,1))
            add(seat,pos=(0,-.9,1.18),scale=(.91,.16,.78),color=(.13,.15,.16,1),hpr=(0,-9,0))
            add(seat,pos=(0,-.94,1.69),scale=(.48,.15,.28),color=(.12,.14,.15,1))
            for dx in (-.29,.29):add(seat,pos=(dx,-.91,1.2),scale=(.025,.02,.62),color=(.58,.56,.5,1))
            seats.append(seat)
        # Low windscreen, no roof or opaque passenger-side window.
        for side in (-1,1):
            add(root,pos=(side*1.08,.89,1.41),scale=(.055,.055,.86),color=(.15,.2,.23,1),hpr=(0,-14,0))
        add(root,pos=(0,.8,1.83),scale=(2.22,.06,.06),color=(.15,.2,.23,1))
        glass=add(root,pos=(0,.9,1.41),scale=(2.08,.018,.79),color=(.62,.82,.88,.16),hpr=(0,-14,0))
        glass.setTransparency(TransparencyAttrib.MAlpha);glass.setDepthWrite(False)
        add(root,shape='ring',pos=(-.62,.39,1.25),scale=(.24,.24,1),color=(.08,.09,.1,1),hpr=(0,65,0))
        wheels=[]
        for side in (-1,1):
            for y in (-1.7,1.65):
                steer=root.attachNewNode('steering-wheel-pivot');steer.setPos(side*1.24,y,.48)
                spin=steer.attachNewNode('rolling-wheel')
                add(spin,shape='cylinder',pos=(-.15,0,0),scale=(.46,.46,.3),color=(.045,.05,.055,1),hpr=(0,0,90))
                rim=add(spin,shape='cylinder',pos=(side*.19,0,0),scale=(.28,.28,.025),color=(.63,.69,.72,1),hpr=(0,0,90))
                for angle in range(0,360,72):
                    a=math.radians(angle)
                    add(spin,pos=(side*.21,math.cos(a)*.15,math.sin(a)*.15),scale=(.026,.15,.035),color=(.17,.2,.22,1),hpr=(angle,0,0))
                wheels.append((steer,spin,y>0))
        for side in (-1,1):
            light=add(root,shape='sphere',pos=(side*.74,2.59,.77),scale=(.27,.055,.13),color=(1,.91,.58,1))
            light.setLightOff()
            rear=add(root,pos=(side*.8,-2.61,.75),scale=(.4,.035,.13),color=(.82,.055,.035,1));rear.setLightOff()
        add(root,pos=(0,2.64,.51),scale=(1.32,.04,.22),color=(.07,.085,.09,1))
        for x in (-.5,-.25,0,.25,.5):add(root,pos=(x,2.67,.51),scale=(.035,.02,.18),color=(.48,.54,.56,1))
        for y in (-2.67,2.67):add(root,pos=(0,y,.38),scale=(2.06,.1,.1),color=(.24,.28,.3,1))
        plate=TextNode('plate');plate.setText('LAST CARD');plate.setAlign(TextNode.ACenter);plate.setTextColor(.8,.85,.85,1)
        label=root.attachNewNode(plate);label.setPos(0,-2.68,.61);label.setH(180);label.setScale(.12)
        fire=root.attachNewNode('passenger-seat-fire');fire.hide()
        flames=[];smoke=[]
        for i in range(14):
            n=add(fire,shape='sphere',color=(1,.38,.035,.55))
            n.setLightOff();n.setTransparency(TransparencyAttrib.MAlpha);n.setDepthWrite(False);flames.append(n)
        for i in range(6):
            n=add(fire,shape='sphere',color=(.23,.24,.25,.18))
            n.setLightOff();n.setTransparency(TransparencyAttrib.MAlpha);n.setDepthWrite(False);smoke.append(n)
        return dict(root=root,paint=paint,wheels=wheels,fire=fire,flames=flames,smoke=smoke,seats=seats)

    def update(self,state,dt):
        self.time+=dt
        for c in state.get('vehicles',[]):
            index=c['index']
            if index not in self.cars:self.cars[index]=self.make_car(index,c['color'])
            actor=self.cars[index];root=actor['root']
            root.setPos(*position(c['x'],c['y']));root.setH(-90-math.degrees(c['angle']))
            for pivot,spin,front in actor['wheels']:
                pivot.setH(-c['steering']*23 if front else 0)
                spin.setP(-math.degrees(c['distance']/100/.46))
            if c['burn_remaining']>0:
                actor['fire'].show()
                for i,n in enumerate(actor['flames']):
                    phase=(self.time*(1.0+i*.03)+i*.21)%1
                    a=i*2.4
                    n.setPos(.62+math.cos(a)*.42,-.35+math.sin(a)*.43,.8+phase*1.5)
                    n.setScale(.14+(1-phase)*.13,.13+(1-phase)*.12,.24+(1-phase)*.35)
                    n.setColor(1,.27+.43*(1-phase),.025,.34*(1-phase))
                for i,n in enumerate(actor['smoke']):
                    phase=(self.time*.35+i/6)%1
                    n.setPos(.62+phase*.3,-.35+math.sin(i)*.2,1.7+phase*2.2)
                    n.setScale(.15+phase*.5);n.setColor(.22,.23,.25,.12*(1-phase))
            else:actor['fire'].hide()
            if c['scorched']:actor['seats'][1].setColorScale(.2,.2,.2,1)

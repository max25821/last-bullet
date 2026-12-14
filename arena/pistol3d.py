"""Hand-mounted pistol and upper-body posing for the city characters."""

import math

from panda3d.core import Mat4, Vec3


# The bundled rig points the hand's +Z axis along the fingers and +X into the grip.
GRIP_ROTATION = Mat4(0,-1,0,0, 0,0,1,0, -1,0,0,0, 0,0,0,1)
UPPER_ARM = ('c_arm_twist_offset.r','arm_stretch.r','forearm_stretch.r','forearm_twist.r','hand.r')
FINGERS = ('index','middle','ring','pinky')


def around(point,rotation):
    return Mat4.translateMat(-point) * rotation * Mat4.translateMat(point)


class SkeletalPistolArm:
    """Animate the flattened arm bones exported with the bundled player model."""

    def __init__(self,model):
        self.actor=model.actor
        self.joints={joint.getName():joint for joint in self.actor.getJoints('modelRoot')}
        self.hand=None
        self.posed=False
        self.controls={}
        self.rest={}
        if 'hand.r' not in self.joints:return
        self.hand=self.actor.exposeJoint(None,'modelRoot','hand.r')
        if not set((*UPPER_ARM,'shoulder.r')).issubset(self.joints) or 'Idle' not in self.actor.getAnimNames():
            return

        self.actor.pose('Idle',0)
        self.actor.update(force=True)
        model.playing=None
        names=list(UPPER_ARM)
        for finger in (*FINGERS,'thumb'):
            names.extend((f'{finger}1.r',f'c_{finger}2.r',f'c_{finger}3.r'))
            if finger!='thumb':names.append(f'c_{finger}1_base.r')
        for name in names:
            joint=self.joints.get(name)
            if not joint:continue
            local=Mat4(joint.getTransform())
            net=Mat4()
            joint.getNetTransform(net)
            if not net.almostEqual(local,.0001):
                self.rest.clear()
                return
            self.rest[name]=local

        self.neutral_shoulder=self.joints['shoulder.r'].getTransform().getRow3(3)
        self.pivot=self.rest[UPPER_ARM[0]].getRow3(3)
        hand=self.rest['hand.r']
        self.inverse_weapon=GRIP_ROTATION * hand
        self.inverse_weapon.setRow(3,Vec3(0,0,0))
        self.inverse_weapon.invertInPlace()
        curl_axis=hand.xformVec(Vec3(0,1,0)).normalized()
        for finger in FINGERS:
            bend=(8,32,28) if finger=='index' else (24,64,40)
            offset=Mat4.identMat()
            for name,degrees in zip((f'{finger}1.r',f'c_{finger}2.r',f'c_{finger}3.r'),bend):
                if name not in self.rest:continue
                moved=self.rest[name] * offset
                turn=around(moved.getRow3(3),Mat4.rotateMat(degrees,curl_axis))
                offset=offset * turn
                self.rest[name]=moved * turn

    def pose(self,pitch,recoil):
        if not self.rest:return
        if not self.posed:
            for name in self.rest:
                self.controls[name]=self.actor.controlJoint(self.controls.get(name),'modelRoot',name)
            self.posed=True
        shoulder=self.joints['shoulder.r'].getTransform().getRow3(3)-self.neutral_shoulder
        rotation=self.inverse_weapon * Mat4.rotateMat(pitch,Vec3(1,0,0))
        position=self.pivot+shoulder+Vec3(0,-.045*recoil,0)
        transform=Mat4.translateMat(-self.pivot) * rotation * Mat4.translateMat(position)
        for name,rest in self.rest.items():self.controls[name].setMat(rest * transform)
        self.actor.update(force=True)

    def release(self):
        if self.posed:
            for name in self.controls:self.actor.releaseJoint('modelRoot',name)
            self.posed=False


class CityPistol:
    def __init__(self,shapes,person):
        figure=person['model']
        self.rig=SkeletalPistolArm(figure) if figure and figure.actor else None
        self.mount=self.rig.hand if self.rig else person.get('hand')
        self.node=None
        self.shot_id=None
        self.shot_age=math.inf
        self.raised=0
        if self.mount is None:return

        self.node=self.mount.attachNewNode('hand-held pistol')
        if self.rig:
            grip=Mat4(GRIP_ROTATION)
            grip.setRow(3,Vec3(.016,.004,.068))
            self.node.setMat(grip)
        else:
            self.node.setPos(.016,.016,-.025)
            self.node.setP(-90)

        metal=(.13,.16,.20,1)
        dark=(.075,.083,.105,1)
        shapes.add(self.node,pos=(0,.043,.013),scale=(.037,.148,.029),color=dark)
        shapes.add(self.node,pos=(0,-.019,-.028),scale=(.034,.046,.078),color=dark,hpr=(0,12,0))
        shapes.add(self.node,pos=(0,-.024,-.067),scale=(.037,.045,.009),color=metal)
        shapes.add(self.node,pos=(0,.022,-.032),scale=(.021,.055,.009),color=metal)
        shapes.add(self.node,pos=(0,.049,-.015),scale=(.021,.01,.043),color=metal)
        self.slide=self.node.attachNewNode('slide')
        shapes.add(self.slide,pos=(0,.048,.036),scale=(.042,.174,.034),color=metal)
        shapes.add(self.slide,pos=(0,-.020,.056),scale=(.030,.014,.009),color=dark)
        shapes.add(self.slide,pos=(0,.119,.056),scale=(.012,.013,.009),color=dark)
        self.flash=self.node.attachNewNode('muzzle flash')
        self.flash.setPos(0,.141,.037)
        shapes.add(self.flash,'sphere',pos=(0,.027,0),scale=(.03,.095,.03),color=(1,.56,.14,1))
        shapes.add(self.flash,'sphere',pos=(0,.017,0),scale=(.019,.063,.019),color=(1,.94,.61,1))
        self.flash.setLightOff()
        self.flash.hide()

    def update(self,person,visible,aim,pitch,shot,server_time,dt):
        if self.node is None:return
        if not visible:
            self.node.hide()
            if self.rig:self.rig.release()
            self.raised=0
            self.shot_age=math.inf
            return

        self.node.show()
        if shot and shot['id']!=self.shot_id:
            self.shot_id=shot['id']
            self.shot_age=max(0,server_time-shot['time'])
            if self.shot_age<.12:self.raised=max(.92,self.raised)
        else:self.shot_age+=dt
        recoil=max(0,1-self.shot_age/.17)**2
        ready=aim or self.shot_age<.24
        self.raised+=(float(ready)-self.raised)*(1-math.exp(-(24 if ready else 13)*dt))
        low_pitch=-57
        aim_pitch=max(-65,min(65,math.degrees(pitch)))
        elevation=low_pitch+(aim_pitch-low_pitch)*self.raised+12*recoil
        if self.rig:self.rig.pose(elevation,recoil)
        else:person['arms'][1].setP(90+elevation)
        self.slide.setY(-.023*recoil)
        if self.shot_age<.082:
            self.flash.setScale(max(.24,1-self.shot_age/.09))
            self.flash.show()
        else:self.flash.hide()

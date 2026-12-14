"""Optional user models, normalized to game dimensions with safe fallbacks."""
import json
import logging
import math
from pathlib import Path

from direct.actor.Actor import Actor
from panda3d.core import Filename, NodePath,LightAttrib,MaterialAttrib

SUPPORTED={'.glb','.gltf','.obj','.egg','.bam'}
ASSETS=Path(__file__).resolve().parents[1]/'assets'
log=logging.getLogger(__name__)


class ModelFigure:
    def __init__(self,root,actor=None,animations=None,grounded=False):
        self.root,self.actor=root,actor
        self.animations=animations or {}
        self.playing=None
        self.grounded=grounded

    def animate(self,moving=False,sprinting=False,*,state=None):
        if not self.actor:return
        state=state or ('run' if sprinting else ('walk' if moving else 'idle'))
        names=self.actor.getAnimNames()
        configured=self.animations.get(state)
        options=configured if isinstance(configured,dict) else {}
        configured_name=options.get('name') if options else configured
        name=configured_name if configured_name in names else next((n for n in names if state in n.casefold()),None)
        if name is None and state in ('drive','talk'):
            idle=self.animations.get('idle')
            options=idle if isinstance(idle,dict) else {}
            idle_name=options.get('name') if options else idle
            name=idle_name if idle_name in names else next((n for n in names if 'idle' in n.casefold()),None)
        if name is None and moving and state not in ('drive','talk'):name=next((n for n in names if 'walk' in n.casefold()),None)
        if name is None:
            if self.playing:self.actor.stop();self.playing=None
            return
        if name!=self.playing:
            self.actor.loop(name,fromFrame=options.get('start'),toFrame=options.get('end'))
            self.playing=name
        self.actor.setPlayRate(float(options.get('rate',1)),name)
        if self.grounded:
            self.actor.update(force=True)
            bounds=self.root.getTightBounds(self.root)
            if bounds:self.actor.setZ(self.actor.getZ()-bounds[0].z)

    def cleanup(self):
        if self.actor:self.actor.cleanup()
        self.root.removeNode()


class AssetLibrary:
    def __init__(self,loader,root=ASSETS):
        self.loader,self.root=loader,Path(root).resolve()
        self.cache={};self.errors=[]
        self.config={}
        manifest=self.root/'models.json'
        if manifest.exists():
            try:
                data=json.loads(manifest.read_text(encoding='utf-8'))
                if not isinstance(data,dict):raise ValueError('Корень models.json должен быть объектом')
                self.config=data
            except (OSError,ValueError) as exc:self.warn(f'models.json: {exc}')

    def warn(self,message):
        if message not in self.errors:self.errors.append(message);log.warning(message)

    def entries(self,role):
        configured=self.config.get(role)
        if isinstance(configured,dict):return [configured]
        if isinstance(configured,list):return [e for e in configured if isinstance(e,dict)]
        if role=='misha':
            path=self.root/'characters/misha.glb'
            return [dict(path='characters/misha.glb',reference_animation='Idle',height_m=1.82,unlit_materials=['Misha actual face photo'])] if path.is_file() else []
        if role=='animals':
            from .animals import ANIMAL_MODELS
            return list(ANIMAL_MODELS)
        folder=self.root/('characters' if role in ('player','npcs') else 'buildings')
        if role=='player':paths=[folder/('player'+ext) for ext in sorted(SUPPORTED)]
        elif role=='npcs':paths=sorted(folder.glob('npc*'))
        else:paths=sorted(folder.glob('*'))
        return [dict(path=str(p.relative_to(self.root))) for p in paths if p.is_file() and p.suffix.lower() in SUPPORTED]

    def load(self,parent,role,index=0,height=1.75,footprint=None):
        entries=self.entries(role)
        if not entries:return None
        entry=entries[index%len(entries)]
        try:
            path=(self.root/entry['path']).resolve()
            if not path.is_relative_to(self.root) or path.suffix.lower() not in SUPPORTED:
                raise ValueError('Нужна модель внутри папки assets: GLB, glTF, OBJ, EGG или BAM')
            if not path.is_file():raise ValueError('Файл не найден')
            height=float(entry.get('height_m',height))
            if not math.isfinite(height) or height<=0:raise ValueError('height_m должен быть положительным числом')
            if path not in self.cache:
                self.cache[path]=self.loader.loadModel(Filename.fromOsSpecific(str(path)),okMissing=True)
            template=self.cache[path]
            if template is None or template.isEmpty():raise ValueError('Не удалось прочитать модель')
            root=parent.attachNewNode('user-model-'+role)
            animated=not template.find('**/+Character').isEmpty()
            actor=Actor(template) if animated else None
            visual=actor if actor else template.copyTo(root)
            if actor:actor.reparentTo(root)
            hpr=entry.get('hpr',[0,0,0]);visual.setHpr(*map(float,hpr))
            if actor and entry.get('reference_animation') in actor.getAnimNames():
                actor.pose(entry['reference_animation'],entry.get('reference_frame',0))
                actor.update(force=True)
            if entry.get('two_sided'):visual.setTwoSided(True)
            if entry.get('unlit'):visual.setLightOff()
            unlit_materials=set(entry.get('unlit_materials',[]))
            if unlit_materials:
                for path in visual.findAllMatches('**/+GeomNode'):
                    node=path.node()
                    for i in range(node.getNumGeoms()):
                        state=node.getGeomState(i);material=state.getAttrib(MaterialAttrib)
                        if material and material.getMaterial().getName() in unlit_materials:
                            node.setGeomState(i,state.setAttrib(LightAttrib.makeAllOff()))
            bounds=visual.getTightBounds()
            if not bounds:raise ValueError('Нет геометрии')
            low,high=bounds;size=high-low
            if size.z<.001:raise ValueError('Высота модели равна нулю: проверь hpr в models.json')
            if footprint:
                scale=min(footprint[0]/max(.001,size.x),footprint[1]/max(.001,size.y),height/size.z)
            else:scale=height/size.z
            visual.setScale(scale)
            visual.setPos(-(low.x+high.x)*.5*scale,-(low.y+high.y)*.5*scale,-low.z*scale)
            root.setPythonTag('model_path',str(path))
            return ModelFigure(root,actor,entry.get('animations',{}),entry.get('grounded',False))
        except Exception as exc:
            if 'root' in locals():
                if 'actor' in locals() and actor:actor.cleanup()
                root.removeNode()
            self.warn(f'{role}: {entry.get("path","?")}: {exc}')
            return None

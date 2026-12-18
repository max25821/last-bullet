"""Server-owned containers, timed fields and the additional consumable cards."""
import math
from . import terrain
from .cards import CARDS,MAX_HAND,MAX_SHIELD

CHEST_CAPACITY = 12
FIRST_AIRDROP_LANDING = 30
AIRDROP_INTERVAL = 60
AIRDROP_DESCENT = 8

EXTRA=frozenset(('airstrike','mine','thorns','cloak','slime','automatic','frag','flamer','poison','antidote','hook','radar','energy','turret','theft','illusion','fridge','ball','trap'))
WORLD_ONLY=frozenset(('mine','cloak','slime','radar','energy','turret','illusion','fridge','ball','trap'))


class ExpansionRules:
    def init_expansion(self):
        self.fields=[];self.bursts=[];self.chests=[]

    def build_chests(self):
        self.chests=[]
        self.next_landing = FIRST_AIRDROP_LANDING
        # A nearby starter cache, then caches spread over the larger arena.
        spots=[]
        for p in self.players:
            if not p.active:continue
            nearby=[(p.x+160*math.cos(i*math.tau/8),p.y+160*math.sin(i*math.tau/8)) for i in range(8)]
            spots.append(next(((x,y) for x,y in nearby if not self.blocked(x,y,65) and not terrain.in_water(x,y) and self.line_clear(p.x,p.y,x,y)),self.free_point(150)))
        spots += [self.free_point(150) for _ in range(27)]
        for x,y in spots:
            if self.blocked(x,y,65):x,y=self.free_point(150)
            self.add_chest(x, y, 1, 3)

        roof = self.rng.choice(terrain.ROOFS)
        x, y = terrain.center(roof)
        chest = self.add_chest(x, y + 155, 3, 5, kind='large', z=self.platform_tops[roof])
        minimum_power = {'heavy': 41, 'barrier': 50, 'medkit': 46}
        kind = self.rng.choice(tuple(minimum_power))
        premium = self.new_card(kind)
        premium['power'] = self.rng.randint(minimum_power[kind], CARDS[kind].maximum)
        support = self.rng.choice(('shield', 'heal')) if kind == 'heavy' else 'attack'
        chest['cards'][:0] = [premium, self.new_card(support)]
        self.add_chest(terrain.POCKET_END-65, terrain.POCKET_Y, 1, 3, z=terrain.TUNNEL_BOTTOM)
        self.add_chest(*terrain.STATION_CHEST, 1, 3)

    def add_chest(self, x, y, minimum, maximum, **details):
        self.serial += 1
        chest = dict(id=self.serial, x=x, y=y, **details)
        kinds = self.rng.choices(list(CARDS), weights=[c.weight for c in CARDS.values()],
                                 k=self.rng.randint(minimum, maximum))
        chest['cards'] = [self.new_card(kind) for kind in kinds]
        self.chests.append(chest)
        return chest

    def update_airdrops(self):
        if self.elapsed < self.next_landing - AIRDROP_DESCENT:
            return
        landing = self.next_landing
        self.next_landing += AIRDROP_INTERVAL
        radius = self.zone_radius_at(landing)
        # Leave room between the landing point and the future zone boundary.
        inner_radius = radius - min(200, radius * 0.25)
        for _ in range(100):
            angle = self.rng.random() * math.tau
            distance = inner_radius * math.sqrt(self.rng.random())
            x = self.zone['x'] + distance * math.cos(angle)
            y = self.zone['y'] + distance * math.sin(angle)
            if (self.blocked(x,y,65) or terrain.in_water(x,y) or terrain.on_open_ramp(x,y)
                    or terrain.at_station(x,y,65)):
                continue
            if any(math.hypot(x-c['x'], y-c['y']) < 110 for c in self.chests):
                continue
            self.add_chest(x, y, 3, 5, lands_at=landing)
            number = 1 + (landing - FIRST_AIRDROP_LANDING) // AIRDROP_INTERVAL
            self.announce(f'Аирдроп №{number}: ищи оранжевый ромб на мини-карте.')
            return

    def nearby_chest(self,player,identity=None, *, stocked_only=False):
        choices=[c for c in self.chests if (identity is None or c['id']==identity)
                 and c.get('lands_at', 0) <= self.elapsed
                 and (not stocked_only or c['cards'])
                 and math.hypot(c['x']-player.x,c['y']-player.y)<240
                 and self.chest_accessible(player, c)]
        return min(choices,key=lambda c:math.hypot(c['x']-player.x,c['y']-player.y)) if choices else None

    def chest_accessible(self, player, chest):
        x, y = chest['x'], chest['y']
        if chest.get('z', 0) != 0:
            return (player.grounded and player.z == chest['z']
                    and self.ray_clear(player.x, player.y, player.z + 40, x, y, chest['z'] + 40))
        return abs(player.z) < 40 and self.line_clear(player.x, player.y, x, y)

    def container_action(self,p,action,slot,expected,container):
        if p.duel is not None:return False
        identity=slot if action=='take' else container
        if type(identity) is not int:return False
        chest=self.nearby_chest(p,identity)
        if not chest:
            self.notify(p,'Подойди к ящику ближе.');return False
        if action in ('take_all', 'store_all'):
            if action == 'take_all':
                source, destination, capacity = chest['cards'], p.deck.hand, MAX_HAND
            else:
                source, destination, capacity = p.deck.hand, chest['cards'], CHEST_CAPACITY
            count = min(len(source), capacity - len(destination))
            if count <= 0:
                return False
            destination.extend(source[:count])
            del source[:count]
            self.notify(p, f'Перенесено карт: {count}')
            return True
        if action=='take':
            if len(p.deck.hand)>=MAX_HAND:
                self.notify(p,'Рука заполнена: освободи слот.');return False
            card=next((c for c in chest['cards'] if c['id']==expected),None)
            if card is None:return False
            p.deck.add(card);chest['cards'].remove(card)
            self.notify(p,f'Взято: {CARDS[card["kind"]].name} {card["power"]}')
        else:
            if type(slot) is not int or not 0<=slot<len(p.deck.hand):return False
            if p.deck.hand[slot]['id']!=expected or len(chest['cards'])>=CHEST_CAPACITY:return False
            chest['cards'].append(p.deck.hand.pop(slot));self.notify(p,'Карта оставлена в ящике.')
        return True

    def add_field(self,kind,p,x=None,y=None,power=0,life=8,radius=300,source_z=None):
        x,y = p.x if x is None else x,p.y if y is None else y
        z = 0 if kind == 'airstrike' or not self.courses else terrain.ground_height(
            x,y,p.z if source_z is None else source_z)
        if kind=='fire':
            existing=next((f for f in self.fields if f['kind']=='fire' and f['owner']==p.index
                           and abs(f.get('z',0)-z)<100 and math.hypot(f['x']-x,f['y']-y)<150),None)
            if existing:existing['life']=max(existing['life'],life);return existing
        self.serial+=1
        f=dict(id=self.serial,kind=kind,owner=p.index,x=x,y=y,z=z,
               power=power,life=life,radius=radius,timer=2,age=0)
        self.fields.append(f);return f

    def expansion_card(self,p,card,duel,angle,pitch,target):
        kind=card['kind'];power=card['power']
        if kind not in EXTRA:return None
        if duel and kind in WORLD_ONLY:
            self.notify(p,'Эта карта используется при исследовании.');return False
        if not duel and kind in ('thorns','poison','antidote','theft'):
            self.notify(p,'Эта карта используется в дуэли.');return False
        if kind=='energy' and p.stamina>=100:
            self.notify(p,'Выносливость уже полная.');return False
        if not duel and kind in ('airstrike','automatic','frag','flamer','hook','slime','fridge','ball'):
            if p.shot_cooldown>0:return False
            if type(angle) not in (int,float) or not math.isfinite(angle):return False
            if type(pitch) not in (int,float) or not math.isfinite(pitch):return False
            if kind=='airstrike':
                if (not isinstance(target,(list,tuple)) or len(target)!=2 or
                    any(type(v) not in (int,float) or not math.isfinite(v) for v in target)):
                    self.notify(p,'Выбери точку удара на карте.');return False
                x,y=target
                if not 0<x<self.width or not 0<y<self.height:return False
                self.add_field('airstrike',p,x,y,power,1.2,350)
            else:self.shoot(p,kind,angle,pitch,power)
        elif not duel:
            if kind in ('mine','turret','trap') and (p.z>40 or self.blocked(p.x,p.y,8)):return False
            if kind=='cloak':p.cloak=power
            elif kind=='radar':p.radar=power
            elif kind=='energy':p.stamina=min(100,p.stamina+power);p.sprint_exhausted=False
            else:
                spec={'trap':(60,55),'mine':(60,100),'turret':(15,1400),'illusion':(power,50)}
                life,radius=spec[kind]
                self.add_field(kind,p,power=power,life=life,radius=radius)
        else:
            enemy=self.players[duel.b if duel.a==p.index else duel.a]
            if kind=='thorns':p.shield=min(MAX_SHIELD,p.shield+power);p.thorns=15
            elif kind=='antidote':p.shield=min(MAX_SHIELD,p.shield+power);p.antidote=True;p.poison_turns=0
            elif kind=='theft':
                if not enemy.deck.hand:
                    self.notify(p,'У соперника нет карт.');return False
                stolen=self.rng.choice(enemy.deck.hand);enemy.deck.hand.remove(stolen)
                # Card being played is removed by the caller before adding this reward.
                return dict(stolen=stolen)
            else:
                multiplier={'automatic':3,'frag':2,'hook':3}.get(kind,1)
                damage = self.parried_damage(duel,enemy,p,power*multiplier)
                if not damage:return True
                self.hit(enemy,damage,p.index)
                if kind=='poison' and not enemy.antidote:
                    enemy.poison_turns=4;enemy.poison_owner=p.index
                if kind=='flamer':enemy.flame_turns=4;enemy.flame_owner=p.index
        return True

    def emit_projectile(self,p,kind,angle,pitch,power):
        speeds={'ball':(1050,0),'rifle':(6500,5000),'automatic':(5800,3500),'hook':(2000,1200),'flamer':(1400,800),'slime':(650,900),'fridge':(650,900),'grenade':(650,900),'frag':(650,900),'turret':(3500,1400)}
        lift = 390 if kind=='ball' else 270 if kind in ('grenade','frag','slime','fridge') else 0
        speed,distance=speeds[kind];self.serial+=1
        self.projectiles.append(dict(id=self.serial,kind=kind,owner=p.index,x=p.x,y=p.y,z=p.z+126,
            vx=math.cos(angle)*math.cos(pitch)*speed,vy=math.sin(angle)*math.cos(pitch)*speed,
            vz=math.sin(pitch)*speed+lift,damage=power,remaining=distance,fuse=1.0))

        if kind=='ball':self.projectiles[-1]['bounces'] = 7

    def turn_effects(self,duel):
        outgoing=duel.turn
        for index in (duel.a,duel.b):
            p=self.players[index]
            for status in ('poison','flame'):
                turns=getattr(p,status+'_turns');owner=getattr(p,status+'_owner')
                if owner==outgoing and turns>0:
                    setattr(p,status+'_turns',turns-1)
                    if turns<=3 and p.alive:
                        self.hit(p,5,owner,retaliation=True)
                        duel.log.append(f'{p.name}: {"яд" if status=="poison" else "горение"} −5')

    def projectile_hit_extra(self,shot,target):
        if shot['kind']=='flamer':target.burn=2.5;target.burn_owner=shot['owner']
        if shot['kind']=='hook' and target.duel is None:
            owner=self.players[shot['owner']]
            dx,dy=owner.x-target.x,owner.y-target.y;d=math.hypot(dx,dy)
            if d>135:
                target.controls={};self.move(target,dx*(d-135)/d,dy*(d-135)/d)
            if math.hypot(owner.x-target.x,owner.y-target.y)<160:owner.cooldown=target.cooldown=0

    def movement_factor(self,p):
        if p.frozen>0:return 0
        factors=[1-f['power']/100 for f in self.fields if f['kind'] in ('slime','fridge') and f['owner']!=p.index
                 and math.hypot(p.x-f['x'],p.y-f['y'])<f['radius'] and abs(p.z-f.get('z',0))<120]
        return min(factors,default=1)

    def step_expansion(self,dt):
        for p in self.players:
            for key in ('cloak','radar','frozen'):setattr(p,key,max(0,getattr(p,key)-dt))
            if p.burn>0:
                p.burn=max(0,p.burn-dt)
                if p.alive and p.duel is None:self.hit(p,5*dt,p.burn_owner,retaliation=True,quiet=True)
        for burst in list(self.bursts):
            burst['timer']-=dt;p=self.players[burst['owner']]
            if not p.alive or p.duel is not None:self.bursts.remove(burst);continue
            if burst['timer']<=0:
                self.emit_projectile(p,burst['kind'],burst['angle']+self.rng.uniform(-.025,.025),burst['pitch'],burst['power'])
                burst['remaining']-=1;burst['timer']+=.12
                if burst['remaining']<=0:self.bursts.remove(burst)
        for f in list(self.fields):
            f['life']-=dt;f['age']+=dt
            owner=self.players[f['owner']]
            candidates=[p for p in self.players if p.alive and p.index!=f['owner'] and p.duel is None
                        and math.hypot(p.x-f['x'],p.y-f['y'])<f['radius'] and abs(p.z-f.get('z',0))<180]
            if f['kind']=='mine' and f['age']>1 and candidates:
                self.blast(dict(x=f['x'],y=f['y'],z=f.get('z',0),owner=f['owner'],damage=f['power']));f['life']=0
            elif f['kind']=='trap' and f['age']>=1:
                feet = [p for p in candidates if p.grounded and abs(p.z-f['z'])<30]
                if feet:
                    target = min(feet,key=lambda p:math.hypot(p.x-f['x'],p.y-f['y']))
                    self.hit(target,f['power'],owner.index)
                    target.frozen = max(target.frozen,2.5)
                    self.notify(target,'Капкан! Движение заблокировано на 2,5 с.')
                    f['life'] = 0
            elif f['kind']=='airstrike' and f['life']<=0:
                self.blast(dict(x=f['x'],y=f['y'],z=70,owner=f['owner'],damage=f['power'],radius=f['radius']))
            elif f['kind']=='fire':
                for p in candidates:self.hit(p,5*dt,f['owner'],retaliation=True,quiet=True)
            elif f['kind']=='turret':
                f['timer']-=dt
                muzzle = f.get('z',0)+100
                visible=[p for p in candidates if self.ray_clear(f['x'],f['y'],muzzle,p.x,p.y,p.z+90)]
                if f['timer']<=0 and visible:
                    enemy=min(visible,key=lambda p:math.hypot(p.x-f['x'],p.y-f['y']))
                    # Independent projectile origin; the owner can move away or be eliminated.
                    class Gun:pass
                    gun=Gun();gun.x,gun.y,gun.z,gun.index=f['x'],f['y'],muzzle-126,f['owner']
                    angle=math.atan2(enemy.y-gun.y,enemy.x-gun.x)
                    pitch=math.atan2(enemy.z+90-muzzle,max(1,math.hypot(enemy.x-gun.x,enemy.y-gun.y)))
                    self.emit_projectile(gun,'turret',angle,pitch,f['power']);f['timer']=2
            if f['life']<=0:
                if f['kind']=='fridge':
                    for p in candidates:p.frozen=max(p.frozen,3);self.notify(p,'Заморозка: движение заблокировано на 3 с.')
                self.fields.remove(f)

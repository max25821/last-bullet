"""Thirteen-player battle royale. Pure Python rules for LAN and training.

Collect cards and enter a turn-based duel on contact. The zone keeps shrinking
during duels; uninvolved players remain free to explore the arena.
"""

from collections import deque
from dataclasses import dataclass, field
import math
import random
import heapq

from . import terrain
from .expansion import ExpansionRules,EXTRA,FIRST_AIRDROP_LANDING
from .cards import CARDS, MAX_HAND, MAX_SHIELD, RANGED, Deck,roll_card

WORLD_W, WORLD_H = 9600, 7200
RADIUS, SPEED = 24, 390
SPRINT_SPEED = 640
GRAVITY, JUMP_SPEED, BODY_HEIGHT, MUZZLE_HEIGHT = 1800, 740, 170, 126
DUEL_DISTANCE=160
PLAYER_COUNT = 13
MAX_BOTS = PLAYER_COUNT - 1
TURN_SECONDS = 8
ZONE_DELAY, ZONE_DURATION = 25, 240
FLEE_COST, FLEE_COOLDOWN = 20, 6
BOT_NAMES = ("КЕДР", "СКИФ", "ИСКРА", "ТУМАН", "ШРАМ", "ВОЛЬТ", "СОВА", "БАРС", "ПЕПЕЛ",
             "РЫСЬ", "ГРОМ", "ИНЕЙ", "САПСАН")


def wall_height(index):
    return 280 + index % 4 * 40


def clamp(value, low, high):
    return max(low, min(high, value))


def circle_rect(x, y, radius, rect):
    rx, ry, rw, rh = rect
    return (x - clamp(x, rx, rx + rw)) ** 2 + (y - clamp(y, ry, ry + rh)) ** 2 < radius ** 2


@dataclass
class Player:
    index: int
    name: str
    bot: bool = True
    active: bool = True
    x: float = 0
    y: float = 0
    angle: float = 0
    health: float = 100
    shield: int = 0
    duel: int | None = None
    cooldown: float = 0
    kills: int = 0
    controls: dict = field(default_factory=dict)
    deck: Deck = field(default_factory=Deck)
    notice: str = ""
    notice_time: float = 0
    haste: float = 0
    shot_cooldown: float = 0
    z: float = 0
    vz: float = 0
    grounded: bool = True
    stamina: float = 100
    pitch: float = 0
    sprinting: bool = False
    sprint_exhausted: bool = False
    cloak: float = 0
    radar: float = 0
    frozen: float = 0
    thorns: int = 0
    antidote: bool = False
    poison_turns: int = 0
    poison_owner: int = 0
    flame_turns: int = 0
    flame_owner: int = 0
    burn: float = 0
    burn_owner: int = 0

    @property
    def alive(self):
        return self.active and self.health > 0


@dataclass
class Duel:
    id: int
    a: int
    b: int
    turn: int
    timer: float = TURN_SECONDS
    log: list[str] = field(default_factory=list)
    opening: bool = True
    parrying: set[int] = field(default_factory=set)


class Match(ExpansionRules):
    capacity = PLAYER_COUNT
    layout_width = 14400
    side_margin = 1000
    width, height = layout_width + 2 * side_margin, 10800
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.players = [Player(i, f"Бот / {BOT_NAMES[i]}") for i in range(self.capacity)]
        self.phase = "waiting"
        self.time = self.elapsed = self.countdown = 0.0
        self.winner = None
        self.result = ""
        self.walls, self.loot, self.duels = [], [], {}
        self.platform_tops = {}
        self.courses = []
        self.projectiles = []
        self.serial = 0
        self.events = deque(maxlen=48)
        self.feed = deque(maxlen=5)
        self.loot_timer = 0
        self.competitive=True
        self.zone = dict(x=800, y=450, radius=1100, initial=1100)
        self.init_expansion()
        self.build_map()

    def configure_population(self,humans,bot_count):
        if self.phase not in ('waiting','game_over'):return False
        humans=set(humans)
        bot_count=max(0,min(int(bot_count),self.capacity-1,self.capacity-len(humans)))
        bots=set(i for i in range(self.capacity) if i not in humans)
        bots=set(sorted(bots)[:bot_count])
        for player in self.players:
            player.active=player.index in humans or player.index in bots
            player.bot=player.index not in humans
            if player.bot:player.name=f'Бот / {BOT_NAMES[player.index]}'
        return True

    def new_card(self,kind):
        self.serial+=1
        return roll_card(kind,self.rng,self.serial)

    def blocked(self, x, y, radius=RADIUS):
        return (x < radius or y < radius or x > self.width - radius
                or y > self.height - radius
                or any(self.walls[i] != terrain.STATION_ROOF and circle_rect(x,y,radius,self.walls[i])
                       for i in self.nearby_walls(x,y,radius)))

    def nearby_walls(self, x, y, radius=RADIUS):
        if getattr(self, '_indexed_walls', None) is not self.walls or getattr(self,'_wall_count',-1)!=len(self.walls):
            self._wall_count=len(self.walls)
            self._indexed_walls = self.walls
            self._wall_grid = {}
            for index,(wx,wy,ww,wh) in enumerate(self.walls):
                for gx in range(int(wx//256),int((wx+ww)//256)+1):
                    for gy in range(int(wy//256),int((wy+wh)//256)+1):
                        self._wall_grid.setdefault((gx,gy),[]).append(index)
        found=set()
        for gx in range(int((x-radius)//256),int((x+radius)//256)+1):
            for gy in range(int((y-radius)//256),int((y+radius)//256)+1):
                found.update(self._wall_grid.get((gx,gy),()))
        return found

    def blocked3d(self,x,y,z,radius=RADIUS):
        if self.courses and z < 0:
            return terrain.underground_solid(x,y,z,radius)
        if x<radius or y<radius or x>self.width-radius or y>self.height-radius:
            return True
        return any(z<self.wall_top(i)-.5 and (self.walls[i] != terrain.STATION_ROOF or z >= terrain.STATION_CEILING)
                   and circle_rect(x,y,radius,self.walls[i])
                   for i in self.nearby_walls(x,y,radius))

    def wall_top(self, index):
        return self.platform_tops.get(tuple(self.walls[index]), wall_height(index))

    def step_vertical(self,player,dt):
        old=player.z
        player.vz-=GRAVITY*dt
        candidate=old+player.vz*dt
        floor = terrain.ground_height(player.x,player.y,old,RADIUS) if self.courses else 0
        if self.courses and old < terrain.TUNNEL_CEILING and terrain.below_ceiling(player.x,player.y):
            head_limit = terrain.TUNNEL_CEILING - BODY_HEIGHT
            if candidate > head_limit:
                candidate, player.vz = head_limit, 0
        for index in self.nearby_walls(player.x,player.y):
            top=self.wall_top(index)
            if self.walls[index] == terrain.STATION_ROOF and old < terrain.STATION_CEILING and circle_rect(player.x,player.y,RADIUS,self.walls[index]):
                if candidate + BODY_HEIGHT > terrain.STATION_CEILING:
                    candidate, player.vz = terrain.STATION_CEILING-BODY_HEIGHT, 0
            if old>=top-.5 and candidate<=top and circle_rect(player.x,player.y,RADIUS*.7,self.walls[index]):
                floor=max(floor,top)
        if candidate<=floor:
            player.z,player.vz,player.grounded=floor,0,True
        else:
            player.z,player.grounded=candidate,False

    def free_point(self, margin=40):
        for _ in range(1000):
            x = self.side_margin + self.rng.uniform(margin, self.layout_width - margin)
            y = self.rng.uniform(margin, self.height - margin)
            if (not self.blocked(x,y,30) and not terrain.in_water(x,y)
                    and not terrain.on_open_ramp(x,y) and not terrain.at_station(x,y,65)):
                return x, y
        return self.width / 2, self.height / 2

    def line_clear(self, ax, ay, bx, by):
        steps = max(1, math.ceil(math.hypot(bx - ax, by - ay) / 8))
        return not any(self.blocked(ax + (bx - ax) * i / steps,
                                    ay + (by - ay) * i / steps, 3)
                       for i in range(1, steps + 1))

    def ray_clear(self,ax,ay,az,bx,by,bz):
        steps=max(1,math.ceil(max(math.hypot(bx-ax,by-ay),abs(bz-az))/28))
        return not any(self.blocked3d(ax+(bx-ax)*i/steps,ay+(by-ay)*i/steps,
                                     az+(bz-az)*i/steps,2) for i in range(1,steps+1))

    def build_map(self):
        self.walls = []
        self.courses = []
        self.platform_tops = {}
        clearings = []
        for course in terrain.COURSES:
            self.courses.append(course)
            self.walls.extend(course)
            self.platform_tops.update((rect,80*level) for level,rect in enumerate(course,1))
            left = min(rect[0] for rect in course)-240
            top = min(rect[1] for rect in course)-240
            right = max(rect[0]+rect[2] for rect in course)+240
            bottom = max(rect[1]+rect[3] for rect in course)+240
            clearings.append((left,top,right-left,bottom-top))
        self.walls.extend(terrain.CHAPELS)
        self.platform_tops.update((r,self.platform_tops[terrain.CATHEDRAL[-1]]) for r in terrain.CHAPELS)
        self.walls.append(terrain.BELL_TOWER)
        self.platform_tops[terrain.BELL_TOWER] = 780
        for left,top,right,bottom in terrain.RIVER_BOUNDS:
            clearings.append((left-80,top-80,right-left+160,bottom-top+160))
        clearings.extend(terrain.BRIDGES)
        # Keep the window's sightline and both approaches clear of random buildings.
        clearings.append((10800,1260,2500,2140))
        self.walls.extend(terrain.STATION_WALLS)
        self.platform_tops.update(terrain.STATION_WALLS)
        for left,top,right,bottom in terrain.RAMP_OPENINGS:
            clearings.append((left-120,top-120,right-left+240,bottom-top+240))
        spawns = list(terrain.STARTS)
        clearings.extend(terrain.ROADS)
        for rect in terrain.house_lots(self.rng):
            x,y,width,height = rect
            if x < 90 or y < 90 or x+width > self.width-90 or y+height > self.height-90:
                continue
            if any(x < cx+cw and cx < x+width and y < cy+ch and cy < y+height
                   for cx,cy,cw,ch in clearings):
                continue
            if any(circle_rect(sx, sy, 110, rect) for sx, sy in spawns):
                continue
            if any(not (x + width + 65 < ax or ax + aw + 65 < x
                        or y + height + 65 < ay or ay + ah + 65 < y)
                   for ax, ay, aw, ah in self.walls):
                continue
            self.walls.append(rect)
        self.rng.shuffle(spawns)
        for player, (x, y) in zip(self.players, spawns):
            player.x, player.y = x, y
        for _ in range(1000):
            zx, zy = self.rng.uniform(self.width/2-500,self.width/2+500),self.rng.uniform(self.height/2-500,self.height/2+500)
            if not self.blocked(zx, zy, 70):
                break
        else:
            zx, zy = self.width/2,self.height/2
        radius = max(math.hypot(x-zx, y-zy) for x in (0, self.width) for y in (0, self.height)) + 20
        self.zone = dict(x=zx, y=zy, radius=radius, initial=radius)
        self.nav_nodes = {(x, y) for x in range(self.width // 80) for y in range(self.height // 80)
                          if not self.blocked(x * 80 + 40, y * 80 + 40, RADIUS + 2)
                          and terrain.ground_height(x*80+40,y*80+40,0) == 0}
        self.water_nodes = {node for node in self.nav_nodes
                            if terrain.in_water(node[0]*80+40,node[1]*80+40)}
        self.loot = []
        for _ in range(48):
            self.spawn_loot()
        self.build_chests()
        # Sparse loose cards remain available beside the containers.
        for _ in range(8):
            cx, cy = self.free_point(80)
            for offset in (-36, 0, 36):
                if not self.blocked(cx + offset, cy, 10) and not terrain.in_water(cx+offset,cy):
                    self.spawn_loot(cx + offset, cy)

    def spawn_loot(self, x=None, y=None, kind=None, blocked_owner=-1,card=None,source_z=0):
        if x is None:
            x, y = self.free_point()
        if card is None:
            kind=kind or self.rng.choices(list(CARDS),[c.weight for c in CARDS.values()])[0]
            card=self.new_card(kind)
        item={key:card[key] for key in ('id','kind','power')}
        item.update(x=x,y=y,blocked_owner=blocked_owner,pickup_after=self.time+1.5)
        if self.courses:
            floor = terrain.ground_height(x,y,source_z)
            if floor < 0:
                item['z'] = floor
        for rect,top in self.platform_tops.items():
            if rect == terrain.STATION_ROOF and source_z < top:
                continue
            if circle_rect(x,y,1,rect):
                item['z'] = top
                break
        self.loot.append(item)
        return item

    def event(self, kind, x=0, y=0, owner=-1, **extra):
        self.serial += 1
        self.events.append(dict(id=self.serial, kind=kind, x=x, y=y,
                                owner=owner, time=self.time, **extra))

    def announce(self, text):
        self.feed.appendleft(text)

    def start(self):
        if self.phase not in ("waiting", "game_over"):
            return False
        for player in self.players:
            player.health, player.shield, player.duel = 100, 0, None
            player.deck=Deck([self.new_card(k) for k in ('attack','attack','shield')] if player.active else [])
            player.controls={}
            player.cooldown, player.kills = 2.5, 0
            player.haste = player.shot_cooldown = 0
            player.z=player.vz=0
            player.grounded=True
            player.stamina=100
            player.pitch=0
            player.sprinting=False
            player.sprint_exhausted=False
            player.notice, player.notice_time = "", 0
            player.cloak=player.radar=player.frozen=player.burn=0
            player.thorns=player.poison_turns=player.flame_turns=0;player.antidote=False
        self.duels.clear()
        self.projectiles.clear()
        self.fields.clear();self.bursts.clear()
        self.events.clear()
        self.feed.clear()
        self.elapsed, self.winner, self.result = 0, None, ""
        self.competitive=sum(p.active for p in self.players)>1
        self.loot_timer = 25
        self.build_map()
        self.phase, self.countdown = "countdown", 3
        self.announce("Найди карты. Переживи зону. Останься последним.")
        self.event("round")
        return True

    def input(self, index, data):
        if not isinstance(data, dict):
            return
        controls = {}
        for axis in ("dx", "dy"):
            value = data.get(axis, 0)
            controls[axis] = clamp(float(value), -1, 1) if type(value) in (int, float) and math.isfinite(value) else 0
        angle = data.get("angle", 0)
        controls["angle"] = float(angle) % math.tau if type(angle) in (int, float) and math.isfinite(angle) else 0
        pitch=data.get('pitch',0)
        controls['pitch']=clamp(float(pitch),-1.25,1.25) if type(pitch) in (int,float) and math.isfinite(pitch) else 0
        for flag in ('sprint','aim'):
            controls[flag]=data.get(flag) is True
        self.players[index].controls = controls

    @staticmethod
    def notify(player, text):
        player.notice, player.notice_time = text, 2.5

    def action(self, index, action, slot=0, angle=None, expected=None, pitch=None,container=None,target=None):
        if self.phase != "playing":
            return False
        player = self.players[index]
        if not player.alive:
            return False
        duel = self.duels.get(player.duel)
        if action in ('take','store','take_all','store_all'):return self.container_action(player,action,slot,expected,container)
        if action=='jump':
            if duel or player.frozen>0 or not player.grounded:return False
            player.vz=JUMP_SPEED
            player.grounded=False
            self.event('jump',player.x,player.y,index,z=player.z)
            return True
        if action=='reload':return False
        if action=='duel':
            return False  # Pairing is automatic, including distance and visibility.
        if action == "flee":
            return self.flee(player, duel)
        if action == "pass":
            if duel is None or duel.turn != index:
                return False
            player.health = max(0, player.health - 8)
            duel.log.append(f"{player.name}: пропуск, −8 HP от усталости")
            self.event("hit", player.x, player.y, index, damage=8)
            self.next_turn(duel)
            self.resolve_deaths()
            self.check_winner()
            return True
        if type(slot) is not int or not 0 <= slot < len(player.deck.hand):
            return False
        instance=player.deck.hand[slot]
        kind=instance['kind']
        if expected is not None and expected!=instance['id']:
            self.notify(player, "Рука обновилась. Выбери карту ещё раз.")
            return False
        if action == "drop":
            if duel:
                self.notify(player, "Во время дуэли сбрасывать карты нельзя")
                return False
            card=player.deck.hand.pop(slot)
            drop_x = player.x+30
            if self.blocked3d(drop_x, player.y, player.z, 1):
                drop_x = player.x
            self.spawn_loot(drop_x,player.y,blocked_owner=index,card=card,source_z=player.z)
            self.notify(player, "Карта сброшена. Можно подобрать другую.")
            return True
        if action != "card":
            return False
        if duel and duel.turn != index:
            self.notify(player, "Сейчас ход соперника")
            return False
        if kind in EXTRA:
            aim_pitch=player.controls.get('pitch',0) if pitch is None else pitch
            result=self.expansion_card(player,instance,duel,angle,aim_pitch,target)
            if result is False:return False
            card=player.deck.use(slot)
            if isinstance(result,dict):player.deck.add(result['stolen'])
            description=f"{player.name}: {CARDS[kind].name} {card['power']}"
            self.notify(player,description);self.event('card',player.x,player.y,index,card=kind)
            if duel:duel.log.append(description);self.next_turn(duel)
            self.resolve_deaths();self.check_winner();return True
        if not duel and CARDS[kind].category=='duel':
            self.notify(player, "Атака и защита применяются в дуэли")
            return False
        if kind == "adrenaline" and duel:
            self.notify(player, "Адреналин применяется вне дуэли")
            return False
        if kind == "adrenaline" and player.haste > 0:
            self.notify(player, "Адреналин уже действует")
            return False
        if CARDS[kind].category == "heal" and player.health >= 100:
            self.notify(player, "Здоровье уже полное")
            return False
        if kind in ("shield", "barrier") and player.shield >= MAX_SHIELD:
            self.notify(player, "Броня уже максимальная")
            return False
        if kind in RANGED and not duel:
            if type(angle) not in (int, float) or not math.isfinite(angle):
                self.notify(player, "Выбери оружие и кликни по карте местности")
                return False
            if player.shot_cooldown > 0:
                return False
            aim_pitch=player.controls.get('pitch',0) if pitch is None else pitch
            if type(aim_pitch) not in (int,float) or not math.isfinite(aim_pitch):
                return False
            card=player.deck.use(slot)
            self.shoot(player,kind,float(angle)%math.tau,clamp(aim_pitch,-1.25,1.25),card['power'])
            self.notify(player,f"{CARDS[kind].name} {card['power']}: карта израсходована")
            return True
        card = player.deck.use(slot)
        power=card['power']
        if CARDS[kind].category == "heal":
            healed = min(power, 100 - player.health)
            player.health += healed
            description = f"{player.name}: лечение +{math.ceil(healed)} HP"
        elif kind in ("shield", "barrier"):
            player.shield = min(MAX_SHIELD, player.shield + power)
            description = f"{player.name}: защита +{power}"
        elif kind == 'parry':
            duel.parrying.add(index)
            description = f'{player.name} готовит парирование'
        elif kind == "adrenaline":
            player.haste=power
            description=f'Адреналин: ускорение на {power} с'
        else:
            target = self.players[duel.b if duel.a == index else duel.a]
            if kind == 'opener' and duel.opening:
                power += 12
            power = self.parried_damage(duel,target,player,power)
            damage, absorbed = self.hit(target, power, index, pierce=kind == "pierce")
            if kind == "vampire" and player.health > 0:
                player.health = min(100, player.health + damage / 2)
            description = f"{player.name}: удар {damage} HP" + (f", броня −{absorbed}" if absorbed else "")
        self.notify(player, description)
        self.event("card", player.x, player.y, index, card=kind)
        if duel:
            duel.log.append(description)
            self.next_turn(duel)
            if kind == 'hammer' and power and player.health > 0 and target.health > 0:
                message = f'{target.name} пропускает ход после удара кувалдой'
                duel.log.append(message)
                self.notify(target,message)
                self.next_turn(duel)
        self.resolve_deaths()
        self.check_winner()
        return True

    def flee(self, player, duel):
        if duel is None or duel.turn != player.index:
            self.notify(player, "Отступить можно только в свой ход")
            return False
        if player.health <= FLEE_COST:
            self.notify(player, "Для отступления нужно больше 20 HP")
            return False
        enemy = self.players[duel.b if duel.a == player.index else duel.a]
        old_x, old_y = player.x, player.y
        player.health -= FLEE_COST
        if player.deck.hand:
            slot = self.rng.randrange(len(player.deck.hand))
            self.spawn_loot(old_x,old_y,blocked_owner=player.index,card=player.deck.hand.pop(slot),source_z=player.z)
            self.loot[-1]["pickup_after"] = self.time + 7
        away = math.atan2(player.y - enemy.y, player.x - enemy.x)
        best = (math.hypot(player.x - enemy.x, player.y - enemy.y), player.x, player.y)
        for offset in (0, -.5, .5, -1, 1, -1.6, 1.6, math.pi):
            angle = away + offset
            x, y = old_x, old_y
            for _ in range(55):
                nx, ny = x + math.cos(angle) * 4, y + math.sin(angle) * 4
                if self.blocked3d(nx, ny, player.z):
                    break
                x, y = nx, ny
            candidate = (math.hypot(x - enemy.x, y - enemy.y), x, y)
            if candidate[0] > best[0]:
                best = candidate
        player.x, player.y = best[1:]
        for participant in (player, enemy):
            participant.duel, participant.shield = None, 0
            participant.cooldown = FLEE_COOLDOWN
            participant.controls = {}
        player.haste = max(player.haste, 2)
        del self.duels[duel.id]
        self.notify(player, "Отступление: −20 HP и потеря карты. Беги!")
        self.notify(enemy, "Соперник отступил и оставил карту")
        self.announce(f"{player.name} отступает из дуэли")
        self.event("escape", old_x, old_y, player.index, tx=player.x, ty=player.y)
        return True

    def hit(self, target, amount, owner, pierce=False,retaliation=False,quiet=False):
        absorbed = 0 if pierce else min(target.shield, amount)
        target.shield -= absorbed
        damage = min(target.health, amount - absorbed)
        target.health = max(0, target.health - damage)
        if target.health <= 0 and target.duel is None and owner != target.index:
            self.players[owner].kills += 1
        if not quiet:self.event("hit", target.x, target.y, target.index, damage=round(damage))
        if target.thorns and not retaliation and amount>0 and owner!=target.index and self.players[owner].alive:
            self.hit(self.players[owner],target.thorns,target.index,retaliation=True)
        return damage, absorbed

    def shoot(self, player, kind, angle, pitch=0,power=None):
        if kind not in RANGED or power is None:return False
        player.angle = angle
        player.shot_cooldown=.45
        self.emit_projectile(player,kind,angle,pitch,power)
        count={'automatic':3,'flamer':8}.get(kind,1)
        if count>1:
            self.bursts.append(dict(owner=player.index,kind=kind,angle=angle,pitch=pitch,power=power,remaining=count-1,timer=.12))
            player.shot_cooldown=count*.12
        self.event("shot", player.x, player.y, player.index, weapon=kind)

    def blast(self, projectile):
        x, y, owner = projectile["x"], projectile["y"], projectile["owner"]
        radius = projectile.get("radius",220)
        for target in self.players:
            if target.index == owner or not target.alive or target.duel is not None:
                continue
            az=projectile.get('z',0)
            distance=math.sqrt((target.x-x)**2+(target.y-y)**2+(target.z+65-az)**2)
            if distance < radius + RADIUS and self.ray_clear(x,y,az+8,target.x,target.y,target.z+65):
                self.hit(target, projectile["damage"] * max(.3, 1 - distance / (radius + RADIUS)), owner)
        self.event("blast", x, y, owner, radius=radius,z=projectile.get('z',0))
        if projectile.get('kind')=='frag' and not projectile.get('fragment'):
            for i in range(8):
                angle=i*math.tau/8;self.serial+=1
                floor = terrain.ground_height(x,y,projectile.get('z',0)) if self.courses else 0
                self.projectiles.append(dict(id=self.serial,kind='frag',fragment=True,owner=owner,x=x,y=y,z=max(floor+70,projectile.get('z',0)),vx=math.cos(angle)*2200,vy=math.sin(angle)*2200,vz=0,damage=12,remaining=650))

    def step_ball(self,shot,dt):
        # Small steps keep fast throws from crossing a player or thin wall in one tick.
        steps = max(1,math.ceil((math.hypot(shot['vx'],shot['vy'],shot['vz'])+GRAVITY*dt)*dt/6))
        step = dt/steps
        for _ in range(steps):
            shot['vz'] -= GRAVITY*step
            bounced = False
            for axis,velocity in (('x','vx'),('y','vy'),('z','vz')):
                x,y,z = shot['x'],shot['y'],shot['z']
                delta = shot[velocity]*step
                if axis=='x':x += delta
                elif axis=='y':y += delta
                else:z += delta
                floor = terrain.ground_height(x,y,shot['z']) if self.courses else 0
                if z<floor+6 or self.blocked3d(x,y,z,6):
                    shot[velocity] *= -.88
                    bounced = True
                else:
                    shot[axis] += delta
            if bounced:
                shot['bounces'] -= 1
                if shot['bounces'] == 0:return False
            for target in self.players:
                if target.index==shot['owner'] or not target.alive or target.duel is not None:continue
                if (math.hypot(shot['x']-target.x,shot['y']-target.y)<RADIUS+6
                        and target.z-6<=shot['z']<=target.z+BODY_HEIGHT+6):
                    self.hit(target,shot['damage'],shot['owner'])
                    self.event('confirm',shot['x'],shot['y'],shot['owner'],z=shot['z'],head=False)
                    return False
        return True

    def step_projectiles(self, dt):
        alive = []
        pending=list(self.projectiles);self.projectiles=[]
        for shot in pending:
            if shot['kind']=='ball':
                if self.step_ball(shot,dt):alive.append(shot)
                continue
            grenade = shot["kind"] in ("grenade","frag","slime","fridge") and not shot.get("fragment")
            if grenade:
                shot["fuse"] -= dt
                for axis, velocity in (("x", "vx"), ("y", "vy")):
                    nx = shot["x"] + (shot[velocity] * dt if axis == "x" else 0)
                    ny = shot["y"] + (shot[velocity] * dt if axis == "y" else 0)
                    if self.blocked3d(nx, ny,shot.get('z',0),6):
                        shot[velocity] *= -.6
                    else:
                        shot[axis] += shot[velocity] * dt
                    shot[velocity] *= max(0, 1 - dt * .8)
                old_z=shot.get('z',0)
                shot['vz']=shot.get('vz',0)-GRAVITY*dt
                candidate=old_z+shot['vz']*dt
                floor = 6 + (terrain.ground_height(shot['x'],shot['y'],old_z) if self.courses else 0)
                if self.courses and old_z < terrain.TUNNEL_CEILING and terrain.below_ceiling(shot['x'],shot['y']) and candidate >= terrain.TUNNEL_CEILING-6:
                    candidate = terrain.TUNNEL_CEILING-6
                    shot['vz'] *= -.35
                for index in self.nearby_walls(shot['x'],shot['y'],6):
                    if (self.walls[index] == terrain.STATION_ROOF and old_z < terrain.STATION_CEILING
                            and candidate >= terrain.STATION_CEILING-6 and circle_rect(shot['x'],shot['y'],6,terrain.STATION_ROOF)):
                        candidate = terrain.STATION_CEILING-6
                        shot['vz'] *= -.35
                    top=self.wall_top(index)+6
                    if old_z>=top and candidate<=top and circle_rect(shot['x'],shot['y'],6,self.walls[index]):floor=max(floor,top)
                if shot['kind'] in ('slime','fridge') and candidate <= floor:
                    kind = shot['kind']
                    field = self.add_field(kind,self.players[shot['owner']],shot['x'],shot['y'],
                                           power=shot['damage'],life=8 if kind=='slime' else 5,radius=300)
                    field['z'] = floor-6
                    continue
                if candidate<floor:
                    shot['z']=floor
                    shot['vz']*= -.35
                else:shot['z']=candidate
                if shot["fuse"] <= 0 and shot["kind"] in ("grenade","frag"):
                    self.blast(shot)
                else:
                    alive.append(shot)
                continue
            speed=math.sqrt(shot['vx']**2+shot['vy']**2+shot.get('vz',0)**2)
            travel = min(speed * dt, shot["remaining"])
            steps = max(1, math.ceil(travel / 4))
            stopped = False
            for _ in range(steps):
                nx = shot["x"] + shot["vx"] / speed * travel / steps
                ny = shot["y"] + shot["vy"] / speed * travel / steps
                nz=shot.get('z',MUZZLE_HEIGHT)+shot.get('vz',0)/speed*travel/steps
                floor = terrain.ground_height(nx,ny,shot.get('z',MUZZLE_HEIGHT)) if self.courses else 0
                if nz<floor+2 or nz>2500 or self.blocked3d(nx,ny,nz,3):
                    stopped = True
                    break
                shot["x"], shot["y"],shot['z'] = nx,ny,nz
                for f in list(self.fields):
                    if f['kind']=='illusion' and f['owner']!=shot['owner'] and math.hypot(nx-f['x'],ny-f['y'])<30 and 0<nz-f.get('z',0)<175:
                        self.fields.remove(f);stopped=True;break
                if stopped:break
                for target in self.players:
                    if target.index == shot["owner"] or not target.alive or target.duel is not None:
                        continue
                    if math.hypot(nx-target.x,ny-target.y)<RADIUS+3 and target.z<=nz<=target.z+BODY_HEIGHT:
                        damage=shot['damage']
                        self.hit(target,damage,shot['owner'])
                        self.projectile_hit_extra(shot,target)
                        self.event('confirm',nx,ny,shot['owner'],z=nz,head=False)
                        stopped = True
                        break
                if stopped:
                    break
            shot["remaining"] -= travel
            if not stopped and shot["remaining"] > 0:
                alive.append(shot)
            else:
                self.event("spark", shot["x"], shot["y"], shot["owner"])
                if shot['kind']=='flamer' and shot.get('z',0)<220:
                    self.add_field('fire',self.players[shot['owner']],shot['x'],shot['y'],5,3,130,source_z=shot['z'])
        self.projectiles = alive+self.projectiles

    def parried_damage(self,duel,target,attacker,power):
        if target.index not in duel.parrying:
            return power
        duel.parrying.remove(target.index)
        remaining = 0 if self.rng.random()<.5 else (power+1)//2
        duel.log.append(f'{target.name}: парирование, урон {power} → {remaining}')
        if self.rng.random()<.5:
            self.hit(attacker,power//2,target.index,retaliation=True)
            duel.log.append(f'{target.name}: контрудар на {power//2}')
        return remaining

    def next_turn(self, duel):
        duel.opening = False
        self.turn_effects(duel)
        duel.turn = duel.b if duel.turn == duel.a else duel.a
        duel.timer = TURN_SECONDS
        duel.log = duel.log[-5:]

    def auto_turn(self, duel):
        player = self.players[duel.turn]
        enemy = self.players[duel.b if duel.a == player.index else duel.a]
        priorities = (["medkit", "heal"] if player.health <= 65 else [])
        priorities += ["hammer"]
        if duel.opening:priorities.append("opener")
        if player.index not in duel.parrying:priorities.append("parry")
        priorities.append("opener")
        priorities += (["pierce"] if enemy.shield else [])
        priorities += ["antidote", "poison", "thorns", "theft", "automatic", "frag", "flamer", "hook", "airstrike", "rifle", "grenade", "heavy", "vampire", "attack", "pierce", "barrier", "shield", "heal", "medkit"]
        for kind in priorities:
            slots=[i for i,c in enumerate(player.deck.hand) if c['kind']==kind]
            for slot in sorted(slots,key=lambda i:player.deck.hand[i]['power'],reverse=True):
                if self.action(player.index,'card',slot):return
        self.action(player.index, "pass")

    def begin_duel(self, a, b):
        self.serial += 1
        duel = Duel(self.serial, a.index, b.index, self.rng.choice([a.index, b.index]))
        duel.log.append("Карты на стол. Зона продолжает сужаться.")
        self.duels[duel.id] = duel
        a.duel = b.duel = duel.id
        a.controls = b.controls = {}
        self.announce(f"Дуэль: {a.name} × {b.name}")
        self.event("duel", (a.x + b.x) / 2, (a.y + b.y) / 2, a.index)

    def resolve_deaths(self):
        for player in self.players:
            if not player.active:continue
            if player.alive or player.health < 0:
                continue
            player.health = -1  # Sentinel: the death has already been processed.
            for card in player.deck.hand:
                angle, radius = self.rng.uniform(0, math.tau), self.rng.uniform(20, 55)
                x, y = player.x + math.cos(angle) * radius, player.y + math.sin(angle) * radius
                if self.blocked(x, y, 8) or (player.z<0 and self.blocked3d(x,y,player.z,1)):
                    x, y = player.x, player.y
                self.spawn_loot(x,y,card=card,source_z=player.z)
            player.deck.hand.clear()
            self.announce(f"{player.name} выбывает")
            self.event("death", player.x, player.y, player.index)
        for duel_id, duel in list(self.duels.items()):
            a, b = self.players[duel.a], self.players[duel.b]
            if not a.alive or not b.alive:
                if a.alive != b.alive:
                    (a if a.alive else b).kills += 1
                for player in (a, b):
                    player.duel, player.shield, player.cooldown = None, 0, 3
                    player.thorns=player.poison_turns=player.flame_turns=0;player.antidote=False
                del self.duels[duel_id]

    def check_winner(self):
        if self.phase != "playing" or not self.competitive:
            return
        alive = [player for player in self.players if player.alive]
        if len(alive) <= 1:
            self.phase = "game_over"
            self.winner = alive[0].index if alive else None
            self.result = f"{alive[0].name} — последний выживший" if alive else "Зона забрала всех. Ничья."
            self.event("finish")

    def move(self, player, dx, dy):
        steps=max(1,math.ceil(math.hypot(dx,dy)/12))
        for _ in range(steps):
            for step_x,step_y in ((dx/steps,0),(0,dy/steps)):
                x,y = player.x+step_x,player.y+step_y
                z = player.z
                if self.courses and (z < 0 or terrain.tunnel_at(x,y)):
                    floor = terrain.ground_height(x,y,z,RADIUS)
                    if player.grounded and abs(floor-z) <= 12:
                        z = floor
                    if z < 0 and terrain.below_ceiling(x,y) and z+BODY_HEIGHT > terrain.TUNNEL_CEILING:
                        continue
                if not self.blocked3d(x,y,z):
                    player.x,player.y,player.z = x,y,z

    def zone_progress_at(self, elapsed):
        return clamp((elapsed - ZONE_DELAY) / ZONE_DURATION, 0, 1) if self.competitive else 0

    def zone_radius_at(self, elapsed):
        progress = self.zone_progress_at(elapsed)
        return self.zone['initial'] * (1 - progress) + 45 * progress

    def step(self, dt):
        dt = clamp(dt, 0, .05)
        self.time += dt
        if self.phase == "countdown":
            self.countdown = max(0, self.countdown - dt)
            if self.countdown < 1e-7:
                self.phase = "playing"
                self.event("start")
            return
        if self.phase != "playing":
            return
        self.elapsed += dt
        self.zone["radius"] = self.zone_radius_at(self.elapsed)
        self.update_airdrops()
        for player in self.players:
            player.cooldown = max(0, player.cooldown - dt)
            player.notice_time = max(0, player.notice_time - dt)
            player.haste = max(0, player.haste - dt)
            player.shot_cooldown = max(0, player.shot_cooldown - dt)
            if not player.alive:
                continue
            if player.duel is None:
                dx, dy = player.controls.get("dx", 0), player.controls.get("dy", 0)
                length = max(1, math.hypot(dx, dy))
                moving=math.hypot(dx,dy)>.1
                if player.stamina<1:player.sprint_exhausted=True
                if player.stamina>=24:player.sprint_exhausted=False
                player.sprinting=bool(player.controls.get('sprint') and not player.controls.get('aim')
                                      and moving and player.frozen<=0 and not player.sprint_exhausted)
                speed=SPRINT_SPEED if player.sprinting else SPEED
                if player.haste>0:speed*=1.35
                if player.controls.get('aim'):speed*=.62
                if player.z >= 0 and terrain.in_water(player.x,player.y):
                    speed *= .32
                speed*=self.movement_factor(player)
                player.stamina=clamp(player.stamina+(-19 if player.sprinting else 13)*dt,0,100)
                self.step_vertical(player,dt)
                self.move(player, dx / length * speed * dt, dy / length * speed * dt)
            else:
                player.sprinting=False
                self.step_vertical(player,dt)
            player.angle = player.controls.get("angle", player.angle)
            player.pitch=player.controls.get('pitch',0)
            distance = math.hypot(player.x - self.zone["x"], player.y - self.zone["y"])
            if distance > self.zone["radius"]:
                player.health = max(0, player.health - (5 + 7 * self.zone_progress_at(self.elapsed)) * dt)
        self.step_expansion(dt)
        self.step_projectiles(dt)
        self.resolve_deaths()
        self.check_winner()
        if self.phase != "playing":
            return
        for duel in list(self.duels.values()):
            duel.timer -= dt
            if duel.timer <= 0 and duel.id in self.duels:
                self.auto_turn(duel)
        free = [p for p in self.players if p.alive and p.duel is None]
        for player in free:
            if player.bot:
                chest=self.nearby_chest(player, stocked_only=True)
                if chest:
                    Bot.loot_chest(player.deck, chest['cards'])
                    if 'lands_at' in chest or chest.get('z',0) != 0:
                        chest.setdefault('inspected_by', set()).add(player.index)
            if len(player.deck.hand) >= MAX_HAND:
                continue
            for loot in list(self.loot):
                if len(player.deck.hand) >= MAX_HAND:
                    break
                if loot["blocked_owner"] == player.index and self.time < loot["pickup_after"]:
                    continue
                if abs(player.z-loot.get('z',0))<35 and math.hypot(player.x-loot['x'],player.y-loot['y'])<60:
                    player.deck.add(loot)
                    self.loot.remove(loot)
                    self.notify(player,f"{CARDS[loot['kind']].name} {loot['power']}")
                    self.event("loot", loot["x"], loot["y"], player.index, card=loot["kind"])
        # A free pair only; busy duelists cannot be intercepted by a third party.
        for i,a in enumerate(free):
            for b in free[i+1:]:
                if (a.duel is None and b.duel is None and a.cooldown<=0 and b.cooldown<=0 and a.cloak<=0 and b.cloak<=0
                        and abs(a.z-b.z)<50 and math.hypot(a.x-b.x,a.y-b.y)<DUEL_DISTANCE
                        and self.ray_clear(a.x,a.y,a.z+100,b.x,b.y,b.z+100)):
                    self.begin_duel(a,b)
        self.loot_timer -= dt
        if self.loot_timer <= 0:
            self.loot_timer = 25
            if len(self.loot) < 90:
                for _ in range(2):
                    for _ in range(80):
                        radius = max(10, self.zone["radius"] - 15) * math.sqrt(self.rng.random())
                        angle = self.rng.uniform(0, math.tau)
                        x = self.zone["x"] + math.cos(angle) * radius
                        y = self.zone["y"] + math.sin(angle) * radius
                        if not self.blocked(x, y, 10) and not terrain.in_water(x,y):
                            self.spawn_loot(x, y)
                            break

    def snapshot(self, viewer):
        public = []
        for player in self.players:
            data = {key: getattr(player, key) for key in (
                "index", "name", "bot", "active", "x", "y", "z", "vz", "grounded", "angle", "pitch", "shield", "duel", "kills", "haste", "cooldown", "stamina", "sprinting", "cloak", "radar", "frozen", "poison_turns", "flame_turns")}
            data.update(health=max(0,player.health) if player.active else 0,alive=player.alive,hand_count=len(player.deck.hand))
            if player.index == viewer:
                data['hand']=[dict(card) for card in player.deck.hand]
                data["notice"] = player.notice if player.notice_time > 0 else ""
            public.append(data)
        viewer_player=self.players[viewer]
        chests=[]
        for c in self.chests:
            public_chest = {k:c[k] for k in ('id','x','y','z','kind','lands_at') if k in c}
            public_chest['count'] = len(c['cards'])
            if self.nearby_chest(viewer_player,c['id']):public_chest['cards']=[dict(card) for card in c['cards']]
            chests.append(public_chest)
        return dict(type="state", world_size=[self.width,self.height],chests=chests,fields=[dict(f) for f in self.fields],you=viewer, phase=self.phase, time=self.time,
                    elapsed=self.elapsed, countdown=self.countdown, winner=self.winner,
                    result=self.result, players=public, walls=self.walls, zone=dict(self.zone),
                    arena_layout=terrain.LAYOUT if self.courses else None,
                    wall_heights=[self.wall_top(i) for i in range(len(self.walls))] if self.platform_tops else [],
                    loot=[{k:v for k,v in item.items() if k in ('id','x','y','z','kind','power')} for item in self.loot],
                    duels=[dict(id=d.id, a=d.a, b=d.b, turn=d.turn, timer=d.timer, log=list(d.log)) for d in self.duels.values()],
                    projectiles=[{k: v for k, v in shot.items() if k not in ("damage", "remaining")}
                                 for shot in self.projectiles],
                    events=list(self.events),feed=list(self.feed),sandbox=not self.competitive)


class Bot:
    """Simple looting, zone avoidance, grid navigation and card play."""

    def platform_waypoint(self, match, bot, target):
        """Return the ground entrance or the next point on a marked jump route."""
        for course in match.courses:
            for goal_index, rect in enumerate(course):
                roof_parts = (rect, *terrain.CHAPELS) if rect == terrain.CATHEDRAL[-1] else (rect,)
                if not any(circle_rect(*target, 1, part) for part in roof_parts):
                    continue
                entry = terrain.entrance(course)
                pos = (bot.x,bot.y)
                if bot.z == match.platform_tops[rect] and any(circle_rect(*pos,RADIUS,part) for part in roof_parts):
                    return target, True
                if not bot.grounded and self.jump_step in course:
                    return terrain.center(self.jump_step), True
                self.jump_step = None
                stage = next((i for i,r in enumerate(course) if bot.z==match.platform_tops[r]
                              and circle_rect(*pos,RADIUS,r)), -1)
                if stage == goal_index:
                    return target, True
                if stage < 0 and math.dist(pos,entry)>65:
                    return entry, False
                next_rect = course[stage+1 if stage<goal_index else stage-1]
                if bot.grounded and circle_rect(*pos,180,next_rect):
                    if match.action(self.index,'jump'):
                        self.jump_step = next_rect
                return terrain.center(next_rect), True
        return target, False

    @staticmethod
    def loot_chest(deck, cards):
        while cards and len(deck.hand) < MAX_HAND:
            deck.add(cards.pop())
        if not cards:
            return

        # Compare like effects. Seconds of cloak and points of damage have
        # different uses, even if one card displays a larger number.
        groups = {'medkit': 'heal', 'heavy': 'attack', 'barrier': 'shield'}
        for i, offered in enumerate(cards):
            kind = offered['kind']
            if kind == 'radar':
                continue  # Bot navigation already knows the loot and player positions.
            group = groups.get(kind, kind)
            weakest = None
            for slot, held in enumerate(deck.hand):
                if held['kind'] == 'radar':
                    weakest = slot
                    break
                if groups.get(held['kind'], held['kind']) != group:
                    continue
                if held['power'] < offered['power'] and (
                        weakest is None or held['power'] < deck.hand[weakest]['power']):
                    weakest = slot
            if weakest is not None:
                deck.hand[weakest], cards[i] = offered, deck.hand[weakest]

    def __init__(self, index, seed=None):
        self.index = index
        self.rng = random.Random(seed)
        self.card_timer = 0
        self.jump_timer=self.rng.uniform(3,7)
        self.reset_navigation()

    def reset_navigation(self):
        self.path = []
        self.tunnel_exit = None
        self.tunnel_pursuit = None
        self.path_timer = 0
        self.jump_step = None
        self.airdrop_target = None
        self.lookout = None
        self.scan_started = None
        self.next_lookout = 0

    def leave_lookout(self, now):
        if self.lookout is not None:
            self.lookout = self.scan_started = None
            self.next_lookout = now + 30
            self.path_timer = 0

    def lookout_target(self, match, bot, nearest):
        now = match.elapsed
        if self.lookout is None:
            if now < self.next_lookout or len(bot.deck.hand) < 4 or self.path_timer > 0:
                return None
            for course in match.courses:
                summit = course[-1]
                cx,cy = summit[0]+summit[2]/2, summit[1]+summit[3]/2
                entrance = terrain.entrance(course)
                if (math.dist((bot.x, bot.y), entrance) <= 1800 and
                        math.hypot(cx-match.zone['x'], cy-match.zone['y']) < match.zone['radius']-400):
                    self.lookout = summit
                    self.lookout_deadline = now + 12
                    break
            if self.lookout is None:
                return None
        x,y,w,h = self.lookout
        center = (x+w/2,y+h/2)
        if now >= self.lookout_deadline or math.dist(center,(match.zone['x'],match.zone['y'])) >= match.zone['radius']-120:
            self.leave_lookout(now)
            return None
        if self.scan_started is None:
            if not (bot.grounded and bot.z == match.platform_tops[self.lookout] and
                    math.dist((bot.x,bot.y),center) < 18):
                return center
            self.scan_started = now
            self.lookout_deadline = now + 6
        if now-self.scan_started < 2:
            # Face a visible opponent, otherwise sweep the horizon once.
            angle = (now-self.scan_started)*math.pi
            if nearest and math.hypot(nearest.x-bot.x,nearest.y-bot.y)<2500 and match.ray_clear(
                    bot.x,bot.y,bot.z+126,nearest.x,nearest.y,nearest.z+85):
                angle = math.atan2(nearest.y-bot.y,nearest.x-bot.x)
            match.input(self.index, dict(dx=0,dy=0,angle=angle))
            return center
        if bot.z > 0:
            course = next(route for route in match.courses if route[-1] == self.lookout)
            px,py = terrain.center(course[-2])
            if abs(center[0]-px) > abs(center[1]-py):
                return (x+w+100 if center[0]>px else x-100, center[1])
            return (center[0], y+h+100 if center[1]>py else y-100)
        self.leave_lookout(now)
        return None

    def nearby_airdrop(self, match, bot):
        # Drops are appended in landing order, a minute apart.
        if not match.chests:
            return None
        drop = match.chests[-1]
        if ('lands_at' not in drop or match.elapsed > drop['lands_at'] + 10
                or not drop['cards'] or self.index in drop.get('inspected_by', ())):
            return None
        if self.airdrop_target == drop['id']:
            return drop
        start, goal = (bot.x, bot.y), (drop['x'], drop['y'])
        budget = 6 * SPRINT_SPEED
        if self.path_timer > 0 or math.dist(start, goal) > budget:
            return None
        route = self.route(match, start, goal)
        points = [start, *route, goal]
        if sum(math.dist(a, b) for a, b in zip(points, points[1:])) <= budget:
            return drop
        return None

    @staticmethod
    def route(match, start, goal):
        cell = 80
        begin = (int(start[0] // cell), int(start[1] // cell))
        end = (int(goal[0] // cell), int(goal[1] // cell))
        if end not in match.nav_nodes:
            end = min(match.nav_nodes, key=lambda n: (n[0] - end[0]) ** 2 + (n[1] - end[1]) ** 2)
        frontier, previous, costs = [(0, begin)], {begin: None}, {begin: 0}
        while frontier:
            _, current = heapq.heappop(frontier)
            if current == end:
                break
            x, y = current
            neighbors = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
            portal = (x*cell+cell/2,y*cell+cell/2)
            link = terrain.PORTAL_LINKS.get(portal) if match.courses else None
            if link:
                (exit_x, exit_y),tunnel = link
                neighbors.append((exit_x//cell,exit_y//cell))
            for nxt in neighbors:
                distance = abs(nxt[0]-x) + abs(nxt[1]-y)
                step_cost = tunnel.length/cell if distance>1 else (4 if nxt in match.water_nodes else 1)
                cost = costs[current] + step_cost
                if nxt in match.nav_nodes and cost < costs.get(nxt, math.inf):
                    costs[nxt] = cost
                    previous[nxt] = current
                    estimate = math.dist(nxt,end)
                    heapq.heappush(frontier, (cost + estimate, nxt))
        if end not in previous:
            end = min(previous, key=lambda n: (n[0] - end[0]) ** 2 + (n[1] - end[1]) ** 2)
        path, current = [], end
        while current != begin:
            path.append((current[0] * cell + cell / 2, current[1] * cell + cell / 2))
            current = previous[current]
        return path[::-1]

    def pursue_underground(self, bot, enemy, tunnel):
        pos = (bot.x, bot.y)
        goal = (enemy.x, enemy.y)
        if bot.z >= 0:
            entrance = min(tunnel.portals, key=lambda p: math.dist(pos,p) + math.dist(p,goal))
            if math.dist(pos,entrance) > 40:
                return entrance, False
        # Turn at the pocket doorway before moving along the other corridor.
        if not tunnel.pocket:
            return goal, True
        in_doorway = terrain.POCKET_NORTH+RADIUS <= bot.y <= terrain.POCKET_SOUTH-RADIUS
        enemy_in_doorway = terrain.POCKET_NORTH+RADIUS <= enemy.y <= terrain.POCKET_SOUTH-RADIUS
        if (enemy_in_doorway and enemy.x > terrain.POCKET_MOUTH-RADIUS and not in_doorway
                or in_doorway and bot.x > terrain.POCKET_MOUTH-RADIUS and not enemy_in_doorway):
            return (terrain.TUNNEL_X,terrain.POCKET_Y), True
        return goal, True

    def step(self,match,dt):
        bot=match.players[self.index]
        if match.phase!='playing' or not bot.alive:return
        self.card_timer-=dt
        if bot.duel is not None:
            self.leave_lookout(match.elapsed)
            duel=match.duels.get(bot.duel)
            if duel and duel.turn==self.index and self.card_timer<=0:
                danger=math.hypot(bot.x-match.zone['x'],bot.y-match.zone['y'])>match.zone['radius']
                if not (danger and bot.health>35 and match.action(self.index,'flee')):match.auto_turn(duel)
                self.card_timer=self.rng.uniform(.9,1.5)
            return
        if bot.health<65 and self.card_timer<=0:
            heals=[i for i,c in enumerate(bot.deck.hand) if CARDS[c['kind']].category=='heal']
            if heals:
                slot=max(heals,key=lambda i:min(bot.deck.hand[i]['power'],100-bot.health))
                if match.action(self.index,'card',slot):self.card_timer=1.2
        zone=match.zone
        danger=math.hypot(bot.x-zone['x'],bot.y-zone['y'])>zone['radius']-120
        enemies=[p for p in match.players if p.index!=self.index and p.alive and p.duel is None]
        nearest=min(enemies,key=lambda p:math.hypot(p.x-bot.x,p.y-bot.y)) if enemies else None
        if nearest is None or nearest.index != self.tunnel_pursuit or nearest.z >= 0:
            self.tunnel_pursuit = None
        distance=math.hypot(nearest.x-bot.x,nearest.y-bot.y) if nearest else math.inf
        if nearest and self.card_timer<=0:
            for slot,card in enumerate(bot.deck.hand):
                if card['kind'] not in RANGED:continue
                reach=1500 if card['kind']=='rifle' else 480
                if distance<reach and distance>DUEL_DISTANCE and match.ray_clear(bot.x,bot.y,bot.z+126,nearest.x,nearest.y,nearest.z+85):
                    angle=math.atan2(nearest.y-bot.y,nearest.x-bot.x)+self.rng.uniform(-.06,.06)
                    pitch=math.atan2(nearest.z+85-bot.z-126,max(1,distance))
                    if match.action(self.index,'card',slot,angle=angle,pitch=pitch,target=[nearest.x,nearest.y]):self.card_timer=1.5
                    break
        if self.card_timer<=0:
            for slot,card in enumerate(bot.deck.hand):
                kind=card['kind']
                useful=((kind=='energy' and bot.stamina<45) or (kind=='cloak' and danger)
                        or (kind in ('mine','trap','turret','illusion') and nearest is not None and distance<1000))
                if useful and match.action(self.index,'card',slot):self.card_timer=1.5;break
        available=[c for c in match.loot+ [c for c in match.chests if c['cards'] and self.index not in c.get('inspected_by', ())] if c.get('z',0)>=0 and math.hypot(c['x']-zone['x'],c['y']-zone['y'])<zone['radius']-30]
        hunting = match.elapsed >= FIRST_AIRDROP_LANDING
        self.path_timer-=dt
        drop = self.nearby_airdrop(match, bot) if not danger and distance >= 700 else None
        drop_id = drop['id'] if drop else None
        if drop_id != self.airdrop_target:
            self.path_timer = 0
        self.airdrop_target = drop_id
        lookout = None
        if danger or drop or distance < 700 or self.tunnel_pursuit is not None:
            self.leave_lookout(match.elapsed)
        else:
            lookout = self.lookout_target(match, bot, nearest)
            if self.scan_started is not None and match.elapsed-self.scan_started < 2:
                return
        pursuing = False
        if danger:target=(zone['x'],zone['y'])
        elif drop:target=(drop['x'],drop['y'])
        elif lookout:target=lookout
        elif nearest and (distance < 700 or self.tunnel_pursuit is not None or (hunting and (len(bot.deck.hand) >= 5 or not available))):
            target=(nearest.x,nearest.y)
            pursuing = True
        elif available and len(bot.deck.hand)<MAX_HAND:
            item=min(available,key=lambda c:math.hypot(c['x']-bot.x,c['y']-bot.y))
            target=(item['x'],item['y'])
        elif not hunting:target=(bot.x,bot.y)
        elif nearest:
            target=(nearest.x,nearest.y)
            pursuing = True
        else:target=(zone['x'],zone['y'])
        if self.tunnel_exit and math.dist((bot.x,bot.y),self.tunnel_exit)<16 and bot.z>=-1:
            self.tunnel_exit = None
            self.path_timer = 0
        enemy_tunnel = terrain.tunnel_at(*target) if pursuing and nearest.z < 0 else None
        bot_tunnel = terrain.tunnel_at(bot.x,bot.y) if bot.z < 0 else None
        tunnel_chase = enemy_tunnel and (bot_tunnel is None or bot_tunnel is enemy_tunnel)
        direct = False
        if tunnel_chase:
            if self.tunnel_pursuit is None:
                self.path_timer = 0
            self.tunnel_pursuit = nearest.index
            self.tunnel_exit = None
            target, direct = self.pursue_underground(bot,nearest,enemy_tunnel)
        elif bot_tunnel and self.tunnel_exit is None:
            self.tunnel_exit = min(bot_tunnel.portals, key=lambda exit: math.dist(exit,target))
        if self.tunnel_exit:
            target = self.tunnel_exit
            if bot_tunnel is terrain.WEST_TUNNEL and bot.z == terrain.TUNNEL_BOTTOM and abs(bot.y-terrain.POCKET_Y)<300:
                chest = next((c for c in match.chests if c.get('z') == terrain.TUNNEL_BOTTOM
                              and c['cards'] and self.index not in c.get('inspected_by', ())),None)
                if chest and not danger and distance >= 700:
                    if terrain.POCKET_NORTH+RADIUS < bot.y < terrain.POCKET_SOUTH-RADIUS:
                        target = (chest['x'], chest['y'])
                    else:
                        target = (terrain.TUNNEL_X, terrain.POCKET_Y)
                elif bot.x >= terrain.POCKET_MOUTH-RADIUS and terrain.POCKET_NORTH <= bot.y <= terrain.POCKET_SOUTH:
                    target = (terrain.POCKET_MOUTH-2*RADIUS,terrain.POCKET_Y)
        if direct or self.tunnel_exit:
            tunnel = enemy_tunnel if direct else terrain.PORTAL_LINKS[self.tunnel_exit][1]
            target = tunnel.waypoint((bot.x,bot.y),target)
        target, climbing = self.platform_waypoint(match, bot, target)
        if climbing or direct or self.tunnel_exit:
            self.path = []
            self.path_timer = 0
        elif self.path_timer<=0:
            self.path=self.route(match,(bot.x,bot.y),target);self.path_timer=.8
        while self.path and math.hypot(bot.x-self.path[0][0],bot.y-self.path[0][1])<16:self.path.pop(0)
        if self.path and self.path[0] in terrain.PORTAL_LINKS:
            other, _ = terrain.PORTAL_LINKS[self.path[0]]
            if math.dist((bot.x,bot.y),other)<80:
                self.tunnel_exit = self.path[0]
        tx,ty=self.path[0] if self.path else target
        dx,dy=tx-bot.x,ty-bot.y;length=max(1,math.hypot(dx,dy))
        match.input(self.index,dict(dx=dx/length,dy=dy/length,angle=math.atan2(dy,dx),sprint=not climbing and (danger or distance>700)))
        if danger and self.card_timer<=0:
            slot=next((i for i,c in enumerate(bot.deck.hand) if c['kind']=='adrenaline'),None)
            if slot is not None and match.action(self.index,'card',slot):self.card_timer=1.2

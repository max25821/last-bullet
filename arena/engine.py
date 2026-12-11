"""Nine-player battle royale. Pure Python rules for LAN and training.

Collect cards and enter a turn-based duel on contact. The zone keeps shrinking
during duels; uninvolved players remain free to explore the arena.
"""

from collections import deque
from dataclasses import dataclass, field
import math
import random
import heapq

from .cards import CARDS, MAX_HAND, MAX_SHIELD, RANGED, Deck

WORLD_W, WORLD_H = 2800, 1600
RADIUS, SPEED = 17, 210
PLAYER_COUNT = 9
TURN_SECONDS = 8
ZONE_DELAY, ZONE_DURATION = 25, 240
FLEE_COST, FLEE_COOLDOWN = 20, 6
BOT_NAMES = ("КЕДР", "СКИФ", "ИСКРА", "ТУМАН", "ШРАМ", "ВОЛЬТ", "СОВА", "БАРС", "ПЕПЕЛ")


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

    @property
    def alive(self):
        return self.health > 0


@dataclass
class Duel:
    id: int
    a: int
    b: int
    turn: int
    timer: float = TURN_SECONDS
    log: list[str] = field(default_factory=list)


class Match:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.players = [Player(i, f"Бот / {BOT_NAMES[i]}") for i in range(PLAYER_COUNT)]
        self.phase = "waiting"
        self.time = self.elapsed = self.countdown = 0.0
        self.winner = None
        self.result = ""
        self.walls, self.loot, self.duels = [], [], {}
        self.projectiles = []
        self.serial = 0
        self.events = deque(maxlen=48)
        self.feed = deque(maxlen=5)
        self.loot_timer = 0
        self.zone = dict(x=800, y=450, radius=1100, initial=1100)
        self.build_map()

    def blocked(self, x, y, radius=RADIUS):
        return (x < radius or y < radius or x > WORLD_W - radius
                or y > WORLD_H - radius
                or any(circle_rect(x, y, radius, rect) for rect in self.walls))

    def free_point(self, margin=40):
        for _ in range(1000):
            x, y = self.rng.uniform(margin, WORLD_W - margin), self.rng.uniform(margin, WORLD_H - margin)
            if not self.blocked(x, y, 30):
                return x, y
        return WORLD_W / 2, WORLD_H / 2

    def line_clear(self, ax, ay, bx, by):
        steps = max(1, math.ceil(math.hypot(bx - ax, by - ay) / 8))
        return not any(self.blocked(ax + (bx - ax) * i / steps,
                                    ay + (by - ay) * i / steps, 3)
                       for i in range(1, steps + 1))

    def build_map(self):
        self.walls = []
        spawns = [(x, y) for y in (240, 800, 1360) for x in (300, 1400, 2500)]
        for _ in range(400):
            if len(self.walls) >= 55:
                break
            width, height = self.rng.choice([(104, 64), (80, 140), (160, 52), (110, 110)])
            x = self.rng.randrange(100, WORLD_W - width - 100)
            y = self.rng.randrange(90, WORLD_H - height - 90)
            rect = (x, y, width, height)
            if any(circle_rect(sx, sy, 110, rect) for sx, sy in spawns):
                continue
            if any(not (x + width + 65 < ax or ax + aw + 65 < x
                        or y + height + 65 < ay or ay + ah + 65 < y)
                   for ax, ay, aw, ah in self.walls):
                continue
            self.walls.append(rect)
        for player, (x, y) in zip(self.players, spawns):
            player.x, player.y = x, y
        for _ in range(1000):
            zx, zy = self.rng.uniform(1200, 1600), self.rng.uniform(650, 950)
            if not self.blocked(zx, zy, 70):
                break
        else:
            zx, zy = 1400, 800  # Central spawn has 110 px clearance.
        radius = max(math.hypot(x-zx, y-zy) for x in (0, WORLD_W) for y in (0, WORLD_H)) + 20
        self.zone = dict(x=zx, y=zy, radius=radius, initial=radius)
        self.nav_nodes = {(x, y) for x in range(WORLD_W // 40) for y in range(WORLD_H // 40)
                          if not self.blocked(x * 40 + 20, y * 40 + 20, RADIUS + 2)}
        self.loot = []
        for _ in range(48):
            self.spawn_loot()
        # Eight small caches amid otherwise sparse loot reward exploration.
        for _ in range(8):
            cx, cy = self.free_point(80)
            for offset in (-36, 0, 36):
                if not self.blocked(cx + offset, cy, 10):
                    self.spawn_loot(cx + offset, cy)

    def spawn_loot(self, x=None, y=None, kind=None, blocked_owner=-1):
        if x is None:
            x, y = self.free_point()
        kind = kind or self.rng.choices(list(CARDS), [c.weight for c in CARDS.values()])[0]
        self.serial += 1
        self.loot.append(dict(id=self.serial, x=x, y=y, kind=kind,
                              blocked_owner=blocked_owner, pickup_after=self.time + 1.5))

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
            player.deck, player.controls = Deck(), {}
            player.cooldown, player.kills = 2.5, 0
            player.haste = player.shot_cooldown = 0
            player.notice, player.notice_time = "", 0
        self.duels.clear()
        self.projectiles.clear()
        self.events.clear()
        self.feed.clear()
        self.elapsed, self.winner, self.result = 0, None, ""
        self.loot_timer = 14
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
        self.players[index].controls = controls

    @staticmethod
    def notify(player, text):
        player.notice, player.notice_time = text, 2.5

    def action(self, index, action, slot=0, angle=None, expected=None):
        if self.phase != "playing":
            return False
        player = self.players[index]
        if not player.alive:
            return False
        duel = self.duels.get(player.duel)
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
        kind = player.deck.hand[slot]
        if expected is not None and expected != kind:
            self.notify(player, "Рука обновилась. Выбери карту ещё раз.")
            return False
        if action == "drop":
            if duel:
                self.notify(player, "Во время дуэли сбрасывать карты нельзя")
                return False
            player.deck.hand.pop(slot)
            self.spawn_loot(player.x + 22, player.y, kind, index)
            self.notify(player, "Карта сброшена. Можно подобрать другую.")
            return True
        if action != "card":
            return False
        if duel and duel.turn != index:
            self.notify(player, "Сейчас ход соперника")
            return False
        if not duel and CARDS[kind].category == "duel":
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
            player.deck.use(slot)
            self.shoot(player, kind, float(angle) % math.tau)
            self.notify(player, f"{CARDS[kind].name}: карта израсходована")
            return True
        card = player.deck.use(slot)
        if card.category == "heal":
            healed = min(card.power, 100 - player.health)
            player.health += healed
            description = f"{player.name}: лечение +{math.ceil(healed)} HP"
        elif kind in ("shield", "barrier"):
            player.shield = min(MAX_SHIELD, player.shield + card.power)
            description = f"{player.name}: защита +{card.power}"
        elif kind == "adrenaline":
            player.haste = card.power
            description = "Адреналин: ускорение на 6 секунд"
        else:
            target = self.players[duel.b if duel.a == index else duel.a]
            damage, absorbed = self.hit(target, card.power, index, pierce=kind == "pierce")
            if kind == "vampire":
                player.health = min(100, player.health + damage / 2)
            description = f"{player.name}: удар {damage} HP" + (f", броня −{absorbed}" if absorbed else "")
        self.notify(player, description)
        self.event("card", player.x, player.y, index, card=kind)
        if duel:
            duel.log.append(description)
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
            self.spawn_loot(old_x, old_y, player.deck.hand.pop(slot), player.index)
            self.loot[-1]["pickup_after"] = self.time + 7
        away = math.atan2(player.y - enemy.y, player.x - enemy.x)
        best = (math.hypot(player.x - enemy.x, player.y - enemy.y), player.x, player.y)
        for offset in (0, -.5, .5, -1, 1, -1.6, 1.6, math.pi):
            angle = away + offset
            x, y = old_x, old_y
            for _ in range(55):
                nx, ny = x + math.cos(angle) * 4, y + math.sin(angle) * 4
                if self.blocked(nx, ny):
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

    def hit(self, target, amount, owner, pierce=False):
        absorbed = 0 if pierce else min(target.shield, amount)
        target.shield -= absorbed
        damage = min(target.health, amount - absorbed)
        target.health = max(0, target.health - damage)
        if target.health <= 0 and target.duel is None and owner != target.index:
            self.players[owner].kills += 1
        self.event("hit", target.x, target.y, target.index, damage=round(damage))
        return damage, absorbed

    def shoot(self, player, kind, angle):
        player.angle = angle
        player.shot_cooldown = .45
        specs = {"pistol": (850, 750, 28, [0]),
                 "rifle": (1150, 1150, 42, [0]),
                 "shotgun": (760, 340, 7, [-.24, -.12, 0, .12, .24]),
                 "grenade": (360, 400, 40, [0])}
        speed, distance, damage, offsets = specs[kind]
        for offset in offsets:
            self.serial += 1
            self.projectiles.append(dict(id=self.serial, kind=kind, owner=player.index,
                                         x=player.x, y=player.y,
                                         vx=math.cos(angle + offset) * speed,
                                         vy=math.sin(angle + offset) * speed,
                                         damage=damage, remaining=distance, fuse=1.0))
        self.event("shot", player.x, player.y, player.index, weapon=kind)

    def blast(self, projectile):
        x, y, owner = projectile["x"], projectile["y"], projectile["owner"]
        radius = 110
        for target in self.players:
            if target.index == owner or not target.alive or target.duel is not None:
                continue
            distance = math.hypot(target.x - x, target.y - y)
            if distance < radius + RADIUS and self.line_clear(x, y, target.x, target.y):
                self.hit(target, projectile["damage"] * max(.3, 1 - distance / (radius + RADIUS)), owner)
        self.event("blast", x, y, owner, radius=radius)

    def step_projectiles(self, dt):
        alive = []
        for shot in self.projectiles:
            grenade = shot["kind"] == "grenade"
            if grenade:
                shot["fuse"] -= dt
                for axis, velocity in (("x", "vx"), ("y", "vy")):
                    nx = shot["x"] + (shot[velocity] * dt if axis == "x" else 0)
                    ny = shot["y"] + (shot[velocity] * dt if axis == "y" else 0)
                    if self.blocked(nx, ny, 6):
                        shot[velocity] *= -.6
                    else:
                        shot[axis] += shot[velocity] * dt
                    shot[velocity] *= max(0, 1 - dt * .8)
                if shot["fuse"] <= 0:
                    self.blast(shot)
                else:
                    alive.append(shot)
                continue
            speed = math.hypot(shot["vx"], shot["vy"])
            travel = min(speed * dt, shot["remaining"])
            steps = max(1, math.ceil(travel / 4))
            stopped = False
            for _ in range(steps):
                nx = shot["x"] + shot["vx"] / speed * travel / steps
                ny = shot["y"] + shot["vy"] / speed * travel / steps
                if self.blocked(nx, ny, 3):
                    stopped = True
                    break
                shot["x"], shot["y"] = nx, ny
                for target in self.players:
                    if target.index == shot["owner"] or not target.alive or target.duel is not None:
                        continue
                    if math.hypot(nx - target.x, ny - target.y) < RADIUS + 3:
                        self.hit(target, shot["damage"], shot["owner"])
                        stopped = True
                        break
                if stopped:
                    break
            shot["remaining"] -= travel
            if not stopped and shot["remaining"] > 0:
                alive.append(shot)
            else:
                self.event("spark", shot["x"], shot["y"], shot["owner"])
        self.projectiles = alive

    def next_turn(self, duel):
        duel.turn = duel.b if duel.turn == duel.a else duel.a
        duel.timer = TURN_SECONDS
        duel.log = duel.log[-5:]

    def auto_turn(self, duel):
        player = self.players[duel.turn]
        enemy = self.players[duel.b if duel.a == player.index else duel.a]
        priorities = (["medkit", "heal"] if player.health <= 65 else [])
        priorities += (["pierce"] if enemy.shield else [])
        priorities += ["rifle", "grenade", "heavy", "shotgun", "vampire", "pistol", "attack", "pierce", "barrier", "shield", "heal", "medkit"]
        for kind in priorities:
            if kind in player.deck.hand and self.action(player.index, "card", player.deck.hand.index(kind)):
                return
        self.action(player.index, "pass")

    def begin_duel(self, a, b):
        self.serial += 1
        duel = Duel(self.serial, a.index, b.index, self.rng.choice([a.index, b.index]))
        duel.log.append("Карты на стол. Зона продолжает сужаться.")
        self.duels[duel.id] = duel
        a.duel = b.duel = duel.id
        a.controls = b.controls = {}
        a.shield = b.shield = 0
        self.announce(f"Дуэль: {a.name} × {b.name}")
        self.event("duel", (a.x + b.x) / 2, (a.y + b.y) / 2, a.index)

    def resolve_deaths(self):
        for player in self.players:
            if player.alive or player.health < 0:
                continue
            player.health = -1  # Sentinel: the death has already been processed.
            for kind in player.deck.hand:
                angle, radius = self.rng.uniform(0, math.tau), self.rng.uniform(20, 55)
                x, y = player.x + math.cos(angle) * radius, player.y + math.sin(angle) * radius
                if self.blocked(x, y, 8):
                    x, y = player.x, player.y
                self.spawn_loot(x, y, kind)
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
                del self.duels[duel_id]

    def check_winner(self):
        if self.phase != "playing":
            return
        alive = [player for player in self.players if player.alive]
        if len(alive) <= 1:
            self.phase = "game_over"
            self.winner = alive[0].index if alive else None
            self.result = f"{alive[0].name} — последний выживший" if alive else "Зона забрала всех. Ничья."
            self.event("finish")

    def move(self, player, dx, dy):
        if not self.blocked(player.x + dx, player.y):
            player.x += dx
        if not self.blocked(player.x, player.y + dy):
            player.y += dy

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
        progress = clamp((self.elapsed - ZONE_DELAY) / ZONE_DURATION, 0, 1)
        self.zone["radius"] = self.zone["initial"] * (1 - progress) + 45 * progress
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
                speed = SPEED * (1.55 if player.haste > 0 else 1)
                self.move(player, dx / length * speed * dt, dy / length * speed * dt)
            player.angle = player.controls.get("angle", player.angle)
            distance = math.hypot(player.x - self.zone["x"], player.y - self.zone["y"])
            if distance > self.zone["radius"]:
                player.health = max(0, player.health - (5 + 7 * progress) * dt)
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
            if len(player.deck.hand) >= MAX_HAND:
                continue
            for loot in list(self.loot):
                if len(player.deck.hand) >= MAX_HAND:
                    break
                if loot["blocked_owner"] == player.index and self.time < loot["pickup_after"]:
                    continue
                if math.hypot(player.x - loot["x"], player.y - loot["y"]) < 35:
                    player.deck.add(loot["kind"])
                    self.loot.remove(loot)
                    self.notify(player, f"Подобрана карта: {CARDS[loot['kind']].name}")
                    self.event("loot", loot["x"], loot["y"], player.index, card=loot["kind"])
        for i, a in enumerate(free):
            for b in free[i + 1:]:
                if (a.duel is None and b.duel is None and a.cooldown <= 0 and b.cooldown <= 0
                        and math.hypot(a.x - b.x, a.y - b.y) < 49):
                    self.begin_duel(a, b)
        self.loot_timer -= dt
        if self.loot_timer <= 0:
            self.loot_timer = 14
            if len(self.loot) < 100:
                for _ in range(2):
                    for _ in range(80):
                        radius = max(10, self.zone["radius"] - 15) * math.sqrt(self.rng.random())
                        angle = self.rng.uniform(0, math.tau)
                        x = self.zone["x"] + math.cos(angle) * radius
                        y = self.zone["y"] + math.sin(angle) * radius
                        if not self.blocked(x, y, 10):
                            self.spawn_loot(x, y)
                            break

    def snapshot(self, viewer):
        public = []
        for player in self.players:
            data = {key: getattr(player, key) for key in (
                "index", "name", "bot", "x", "y", "angle", "shield", "duel", "kills", "haste", "cooldown")}
            data.update(health=max(0, player.health), alive=player.alive, hand_count=len(player.deck.hand))
            if player.index == viewer:
                data["hand"] = list(player.deck.hand)
                data["notice"] = player.notice if player.notice_time > 0 else ""
            public.append(data)
        return dict(type="state", you=viewer, phase=self.phase, time=self.time,
                    elapsed=self.elapsed, countdown=self.countdown, winner=self.winner,
                    result=self.result, players=public, walls=self.walls, zone=dict(self.zone),
                    loot=[{k: v for k, v in item.items() if k in ("id", "x", "y", "kind")} for item in self.loot],
                    duels=[dict(id=d.id, a=d.a, b=d.b, turn=d.turn, timer=d.timer, log=list(d.log)) for d in self.duels.values()],
                    projectiles=[{k: v for k, v in shot.items() if k not in ("damage", "remaining")}
                                 for shot in self.projectiles],
                    events=list(self.events), feed=list(self.feed))


class Bot:
    """Simple looting, zone avoidance, grid navigation and card play."""

    def __init__(self, index, seed=None):
        self.index = index
        self.rng = random.Random(seed)
        self.path = []
        self.path_timer = self.card_timer = 0

    @staticmethod
    def route(match, start, goal):
        cell = 40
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
            for nxt in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                cost = costs[current] + 1
                if nxt in match.nav_nodes and cost < costs.get(nxt, math.inf):
                    costs[nxt] = cost
                    previous[nxt] = current
                    estimate = abs(nxt[0] - end[0]) + abs(nxt[1] - end[1])
                    heapq.heappush(frontier, (cost + estimate, nxt))
        if end not in previous:
            end = min(previous, key=lambda n: (n[0] - end[0]) ** 2 + (n[1] - end[1]) ** 2)
        path, current = [], end
        while current != begin:
            path.append((current[0] * cell + cell / 2, current[1] * cell + cell / 2))
            current = previous[current]
        return path[::-1]

    def step(self, match, dt):
        bot = match.players[self.index]
        if match.phase != "playing" or not bot.alive:
            return
        self.card_timer -= dt
        if bot.duel is not None:
            duel = match.duels.get(bot.duel)
            if duel and duel.turn == self.index and self.card_timer <= 0:
                danger = math.hypot(bot.x-match.zone["x"], bot.y-match.zone["y"]) > match.zone["radius"]
                if not (danger and bot.health > 35 and match.action(self.index, "flee")):
                    match.auto_turn(duel)
                self.card_timer = self.rng.uniform(.8, 1.5)
            return
        if bot.health < 65 and self.card_timer <= 0:
            for kind in ("medkit", "heal"):
                if kind in bot.deck.hand:
                    match.action(self.index, "card", bot.deck.hand.index(kind))
                    self.card_timer = 1.2
                    break
        enemies = [p for p in match.players if p.index != self.index and p.alive and p.duel is None]
        if enemies and self.card_timer <= 0:
            enemy = min(enemies, key=lambda p: math.hypot(p.x-bot.x, p.y-bot.y))
            distance = math.hypot(enemy.x-bot.x, enemy.y-bot.y)
            for kind, reach in (("rifle", 1050), ("pistol", 650), ("shotgun", 260), ("grenade", 340)):
                if kind in bot.deck.hand and distance < reach and match.line_clear(bot.x, bot.y, enemy.x, enemy.y):
                    aim = math.atan2(enemy.y-bot.y, enemy.x-bot.x) + self.rng.uniform(-.13, .13)
                    if match.action(self.index, "card", bot.deck.hand.index(kind), angle=aim):
                        self.card_timer = self.rng.uniform(.9, 1.6)
                        break
        zone = match.zone
        danger = math.hypot(bot.x - zone["x"], bot.y - zone["y"]) > zone["radius"] - 80
        if danger:
            target = (zone["x"], zone["y"])
        else:
            available = [item for item in match.loot if math.hypot(item["x"] - zone["x"], item["y"] - zone["y"]) < zone["radius"] - 30]
            if enemies and (len(bot.deck.hand) >= 6 or not available):
                enemy = min(enemies, key=lambda p: math.hypot(p.x - bot.x, p.y - bot.y))
                target = (enemy.x, enemy.y)
            elif available and len(bot.deck.hand) < MAX_HAND:
                loot = min(available, key=lambda p: math.hypot(p["x"] - bot.x, p["y"] - bot.y))
                target = (loot["x"], loot["y"])
            else:
                target = (zone["x"], zone["y"])
        self.path_timer -= dt
        if self.path_timer <= 0:
            self.path = self.route(match, (bot.x, bot.y), target)
            self.path_timer = .8
        while self.path and math.hypot(bot.x - self.path[0][0], bot.y - self.path[0][1]) < 12:
            self.path.pop(0)
        tx, ty = self.path[0] if self.path else target
        dx, dy = tx - bot.x, ty - bot.y
        length = max(1, math.hypot(dx, dy))
        match.input(self.index, dict(dx=dx / length, dy=dy / length, angle=math.atan2(dy, dx)))
        if danger and "adrenaline" in bot.deck.hand and self.card_timer <= 0:
            if match.action(self.index, "card", bot.deck.hand.index("adrenaline")):
                self.card_timer = 1.2

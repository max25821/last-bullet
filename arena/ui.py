"""Pygame interface. All artwork is drawn locally; no asset downloads."""

import array
import ipaddress
import math
import os
import queue
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame as pg

from .cards import CARDS, MAX_HAND, RANGED
from .discovery import discover_cities
from .engine import FLEE_COST, MAX_BOTS, PLAYER_COUNT, WORLD_H, WORLD_W, ZONE_DELAY, clamp
from .network import Client, GameServer, PORT, PROTOCOL, RoomJoinError, local_addresses
from . import VERSION

WIDTH, HEIGHT = 1440, 900
BG = (12, 18, 26)
PANEL = (21, 30, 40)
LINE = (48, 61, 73)
WHITE = (237, 242, 232)
MUTED = (143, 160, 167)
LIME = (202, 244, 132)
RED = (255, 126, 115)
BLUE = (110, 198, 255)
PLAYER_COLORS = (LIME, BLUE, (242, 195, 112), (194, 166, 255), (249, 147, 197),
                 (96, 223, 201), (255, 174, 96), (163, 188, 230), (225, 229, 156),
                 (238, 107, 112), (116, 204, 248), (221, 175, 140), (188, 140, 216))
VIEW = pg.Rect(0, 0, WIDTH, HEIGHT)


class Sounds:
    def __init__(self):
        self.enabled = True
        self.sounds = {}
        if not pg.mixer.get_init():
            return
        rate, _, channels = pg.mixer.get_init()
        for name, frequency, duration in (("loot", 760, .08), ("card", 400, .12),
                                           ("hit", 140, .10), ("duel", 260, .24),
                                           ("shot", 90, .09), ("blast", 65, .28), ("escape", 330, .15),
                                           ("finish", 520, .4), ("start", 660, .15)):
            samples = array.array("h")
            for i in range(int(rate * duration)):
                t = i / rate
                envelope = (1 - t / duration) ** 2
                wave = math.sin(math.tau * frequency * t) + .25 * math.sin(math.tau * frequency * 1.5 * t)
                sample = int(wave * envelope * 2300)
                for _ in range(channels):
                    samples.append(sample)
            self.sounds[name] = pg.mixer.Sound(buffer=samples.tobytes())

    def play(self, name):
        if self.enabled and name in self.sounds:
            self.sounds[name].play()


class App:
    def __init__(self, size=(1280, 800)):
        pg.mixer.pre_init(22050, -16, 1, 512)
        pg.init()
        pg.display.set_caption(f"Последняя карта v{VERSION} · LAN Battle Royale")
        self.window = pg.display.set_mode(size, pg.RESIZABLE)
        self.canvas = pg.Surface((WIDTH, HEIGHT))
        self.world = pg.Surface(VIEW.size)
        self.clock = pg.time.Clock()
        self.fonts = {}
        self.sounds = Sounds()
        self.running = True
        self.page = "menu"
        self.name = "Игрок"
        self.bot_count=MAX_BOTS
        self.address = ""
        self.addresses = []
        self.focus = "name"
        self.select_all = False
        self.error = ""
        self.server = self.client = None
        self.city_rooms=[]
        self.city_room_page=0
        self.state = None
        self.results = queue.Queue()
        self.connection_token = 0
        self.buttons, self.fields, self.card_rects = [], {}, []
        self.mouse = (-100, -100)
        self.selected = 0
        self.aiming = None
        self.paused = False
        self.spectating = None
        self.positions = {}
        self.last_event = 0
        self.effects = []
        self.camera = (0, 0)
        self.fullscreen = False
        pg.key.start_text_input()

    def font(self, size, bold=False):
        key = size, bold
        if key not in self.fonts:
            self.fonts[key] = pg.font.SysFont("arial,dejavusans,liberationsans", size, bold=bold)
        return self.fonts[key]

    def text(self, text, x, y, size=18, color=WHITE, bold=False, align="left", surface=None):
        target = surface or self.canvas
        image = self.font(size, bold).render(str(text), True, color)
        rect = image.get_rect(topleft=(round(x), round(y)))
        if align == "center":
            rect.midtop = round(x), round(y)
        elif align == "right":
            rect.topright = round(x), round(y)
        target.blit(image, rect)
        return rect

    def wrap(self, text, x, y, width, size=16, color=MUTED, line=24, surface=None):
        for paragraph in text.split("\n"):
            current = ""
            for word in paragraph.split():
                test = (current + " " + word).strip()
                if self.font(size).size(test)[0] > width and current:
                    self.text(current, x, y, size, color, surface=surface)
                    y += line
                    current = word
                else:
                    current = test
            self.text(current, x, y, size, color, surface=surface)
            y += line
        return y

    def panel(self, rect, color=PANEL, border=LINE, radius=14, surface=None):
        target = surface or self.canvas
        pg.draw.rect(target, color, rect, border_radius=radius)
        if border:
            pg.draw.rect(target, border, rect, 1, border_radius=radius)

    def button(self, rect, label, action, primary=False, enabled=True, size=17):
        rect = pg.Rect(rect)
        hover = rect.collidepoint(self.mouse) and enabled
        fill = LIME if primary else ((43, 58, 67) if hover else (30, 42, 52))
        if primary and hover:
            fill = (220, 255, 166)
        if not enabled:
            fill = (29, 36, 43)
        self.panel(rect, fill, None if primary else LINE, 10)
        color = BG if primary and enabled else (WHITE if enabled else MUTED)
        self.text(label, rect.centerx, rect.y + (rect.h - size) / 2 - 3, size, color, True, "center")
        if enabled:
            self.buttons.append((rect, action))

    def field(self, key, rect, placeholder):
        rect = pg.Rect(rect)
        focused = self.focus == key
        self.panel(rect, (13, 21, 29), LIME if focused else LINE, 9)
        value = self.name if key == "name" else self.address
        if focused and self.select_all and value:
            pg.draw.rect(self.canvas, (56, 76, 72), (rect.x + 13, rect.y + 12, min(rect.w - 26, self.font(17).size(value)[0]), 26))
        clip = self.canvas.get_clip()
        self.canvas.set_clip(rect.inflate(-24, -4))
        self.text(value or placeholder, rect.x + 14, rect.y + 15, 17, WHITE if value else MUTED)
        if focused and int(time.monotonic() * 2) % 2 == 0:
            cx = rect.x + 15 + self.font(17).size(value)[0]
            pg.draw.line(self.canvas, LIME, (cx, rect.y + 14), (cx, rect.bottom - 14), 1)
        self.canvas.set_clip(clip)
        self.fields[key] = rect

    @staticmethod
    def icon(surface, kind, center, size, color, width=3):
        x, y = center
        s = size
        codes={'airstrike':'A','mine':'!','thorns':'S','cloak':'C','slime':'~','automatic':'3','frag':'8','flamer':'F','poison':'P','antidote':'+','hook':'J','radar':'R','energy':'E','turret':'T','theft':'?','illusion':'I','fridge':'*'}
        codes.update(opener='1',parry='X',ball='O',trap='W')
        if kind in codes:
            pg.draw.circle(surface,color,(round(x),round(y)),max(2,round(s)),width)
            glyph=pg.font.Font(None,max(12,round(s*1.55))).render(codes[kind],True,color)
            surface.blit(glyph,glyph.get_rect(center=(round(x),round(y))))
        elif kind=='hammer':
            pg.draw.line(surface,color,(x-s*.65,y+s*.85),(x+s*.35,y-s*.45),width)
            pg.draw.polygon(surface,color,[(x-s*.25,y-s*.8),(x+s*.12,y-s*1.1),
                                           (x+s,y-s*.38),(x+s*.65,y-s*.02)])
        elif kind=='rifle':
            pg.draw.lines(surface,color,False,[(x-s*1.2,y+s*.35),(x-s*.65,y),(x+s*.45,y),
                                              (x+s*.45,y-s*.25),(x-s*.65,y-s*.25),
                                              (x-s*1.2,y-s*.05),(x-s*1.2,y+s*.35)],width)
            pg.draw.line(surface,color,(x+s*.45,y-s*.14),(x+s*1.3,y-s*.14),width)
            pg.draw.line(surface,color,(x-s*.1,y),(x-s*.25,y+s*.5),width)
            pg.draw.line(surface,color,(x-s*.4,y-s*.52),(x+s*.2,y-s*.52),width)
        elif kind == "grenade":
            pg.draw.circle(surface, color, (round(x), round(y+s*.15)), round(s*.7), width)
            pg.draw.line(surface, color, (x-s*.2, y-s*.6), (x+s*.2, y-s*.9), width)
            pg.draw.circle(surface, color, (round(x+s*.44), round(y-s*.8)), max(2, round(s*.2)), max(1, width-1))
        elif kind == "adrenaline":
            pg.draw.polygon(surface, color, [(x+s*.1,y-s),(x-s*.7,y+s*.12),(x-s*.06,y+s*.12),
                                             (x-s*.12,y+s),(x+s*.75,y-s*.2),(x+s*.1,y-s*.2)], width)
        elif kind in ("attack", "heavy", "pierce", "vampire"):
            points = [(x - s * .62, y + s * .65), (x + s * .57, y - s * .72),
                      (x + s * .75, y - s * .72), (x + s * .72, y - s * .49),
                      (x - s * .48, y + s * .80)]
            pg.draw.polygon(surface, color, points, width)
            pg.draw.line(surface, color, (x - s * .7, y + s * .2), (x - s * .15, y + s * .72), width)
            pg.draw.line(surface, color, (x - s * .65, y + s * .72), (x - s * .9, y + s * .95), width)
            if kind in ("heavy", "vampire"):
                pg.draw.circle(surface, color, (round(x+s*.65), round(y+s*.6)), max(2, round(s*.17)))
        elif kind in ("shield", "barrier"):
            points = [(x, y - s), (x + s * .8, y - s * .65), (x + s * .65, y + s * .3),
                      (x, y + s), (x - s * .65, y + s * .3), (x - s * .8, y - s * .65)]
            pg.draw.polygon(surface, color, points, width)
            pg.draw.lines(surface, color, False, [(x - s * .35, y), (x - s * .05, y + s * .3), (x + s * .4, y - s * .28)], width)
            if kind == "barrier":
                pg.draw.line(surface, color, (x-s*.5, y-s*.45), (x+s*.5,y-s*.45), max(1,width-1))
        else:
            a, b = s * .3, s * .85
            points = [(x-a,y-b),(x+a,y-b),(x+a,y-a),(x+b,y-a),(x+b,y+a),(x+a,y+a),
                      (x+a,y+b),(x-a,y+b),(x-a,y+a),(x-b,y+a),(x-b,y-a),(x-a,y-a)]
            pg.draw.polygon(surface, color, points, width)

    def backdrop(self):
        self.canvas.fill(BG)
        for x in range(0, WIDTH, 48):
            pg.draw.line(self.canvas, (18, 27, 34), (x, 0), (x, HEIGHT))
        for y in range(0, HEIGHT, 48):
            pg.draw.line(self.canvas, (18, 27, 34), (0, y), (WIDTH, y))
        pg.draw.line(self.canvas, LINE, (28, 93), (1412, 93))
        self.text("П К", 40, 30, 25, LIME, True)
        self.text("ПОСЛЕДНЯЯ КАРТА", 116, 31, 22, WHITE, True)
        self.text(f"КАРТОЧНЫЕ ДУЭЛИ  /  ДО {PLAYER_COUNT} ИГРОКОВ  /  v{VERSION}", 1396, 36, 13, MUTED, align="right")

    def menu(self):
        self.backdrop()
        self.text("ЛУТАЙ. ДУМАЙ. ВЫЖИВАЙ.", 66, 154, 15, LIME, True)
        self.text("ПОСЛЕДНЯЯ", 60, 193, 76, WHITE, True)
        self.text("КАРТА", 60, 275, 98, LIME, True)
        self.wrap("Собирай карты. Сблизился — играй один на один.\nСлучайные значения меняют каждую дуэль.",67,400,750,22,WHITE,31)
        for x,label in ((67,'СЛУЧАЙНАЯ КАРТА'),(288,'LAN: MAC + WINDOWS'),(530,f'0–{MAX_BOTS} БОТОВ НА ВЫБОР')):
            self.text(label, x, 494, 12, MUTED, True)
        # Three oversized collectible cards form the hero artwork.
        for i, (kind, angle) in enumerate((("attack", 12), ("shield", -2), ("heal", -14))):
            card = CARDS[kind]
            tile = pg.Surface((184, 220), pg.SRCALPHA)
            pg.draw.rect(tile, (24, 36, 45), (0, 0, 184, 220), border_radius=15)
            pg.draw.rect(tile, card.color, (0, 0, 184, 220), 2, border_radius=15)
            self.text("П К  /  0" + str(i + 1), 17, 15, 12, card.color, True, surface=tile)
            self.icon(tile, kind, (92, 92), 33, card.color, 4)
            self.text(card.name, 92, 151, 20, WHITE, True, "center", tile)
            unit=('УРОНА','БРОНИ','ЗДОРОВЬЯ')[i]
            self.text(f'{card.minimum}–{card.maximum} {unit}',92,184,12,card.color,align='center',surface=tile)
            tile = pg.transform.rotozoom(tile, angle, 1)
            self.canvas.blit(tile, (91 + i * 205, 560 + (14 if i != 1 else 0)))
        self.panel((926, 148, 454, 663))
        self.text("ВЫХОД НА АРЕНУ", 954, 176, 25, WHITE, True)
        self.text("ИМЯ ИГРОКА", 956, 228, 12, MUTED, True)
        self.field("name", (954, 250, 398, 52), "Как тебя зовут?")
        self.button((954, 326, 398, 57), "СОЗДАТЬ LAN-КОМНАТУ  →", "host", True)
        self.button((954,395,398,51),f'ТРЕНИРОВКА · БОТОВ: {self.bot_count}','practice')
        self.text(f'БОТОВ В НОВОЙ ИГРЕ: {self.bot_count}',956,459,11,MUTED,True)
        self.button((1226,452,55,25),'−','menu_bots_minus',enabled=self.bot_count>0,size=17)
        self.button((1297,452,55,25),'+','menu_bots_plus',enabled=self.bot_count<MAX_BOTS,size=17)
        self.button((954,490,194,49),'ГТА 6 · СОЛО','freeworld',size=14)
        self.button((1158,490,194,49),'ГТА 6 · СОЗДАТЬ ОНЛАЙН','city_host',size=12)
        pg.draw.line(self.canvas, LINE, (954, 550), (1352, 550))
        self.text("ПОДКЛЮЧИТЬСЯ К ДРУГУ",956,568,12,MUTED,True)
        self.field("address",(954,590,398,48),"IP хоста, например 172.20.10.2")
        self.button((954,651,194,49),'НАЙТИ ГОРОД','city_find',True,size=14)
        self.button((1158,651,194,49),'ПО АДРЕСУ  →','join',size=14)
        if self.error:
            self.wrap(self.error,956,718,394,13,RED,20)
        else:
            self.wrap('Поиск города работает в общей локальной сети.\nДля арены или удалённой комнаты введи адрес.',956,724,394,13,MUTED,22)
        self.text("WASD / СТРЕЛКИ — ДВИЖЕНИЕ     1–8 — КАРТЫ     F11 — ПОЛНЫЙ ЭКРАН", 66, 860, 12, MUTED)

    def connect(self, mode):
        if self.page == "connecting":
            return
        self.error = ""
        host, port = "127.0.0.1", PORT
        if mode == "join":
            raw = self.address.strip()
            if not raw:
                self.find_city()
                return
            try:
                if ":" in raw:
                    host, port_text = raw.rsplit(":", 1)
                    port = int(port_text)
                else:
                    host = raw
                if host != "localhost":
                    ipaddress.IPv4Address(host)
                if not 1 <= port <= 65535:
                    raise ValueError()
            except (ValueError, ipaddress.AddressValueError):
                self.error = "Введи IPv4-адрес из комнаты друга. Порт можно указать через двоеточие."
                return
        self.page, self.focus = "connecting", None
        self.connection_token += 1
        token = self.connection_token
        name = self.name.strip() or "Игрок"
        bots=self.bot_count
        def work():
            server = client = None
            try:
                if mode != "join":
                    server = GameServer(host="127.0.0.1" if mode == "practice" else "0.0.0.0",
                                        port=0 if mode == "practice" else PORT,bot_count=bots,city=mode=='city_host').start()
                    port_actual = server.port
                else:
                    port_actual = port
                client = Client(host, port_actual, name)
                addresses = local_addresses() if mode in ('host','city_host') else []
                self.results.put((token, server, client, addresses, "", mode))
            except (OSError, ValueError, ConnectionError) as exc:
                if client:
                    client.close()
                if server:
                    server.close()
                text = str(exc)
                if isinstance(exc, RoomJoinError):
                    # ConnectionError inherits OSError: preserve the host's
                    # version/full-room/started-match explanation before it.
                    text = str(exc)
                elif isinstance(exc, (TimeoutError, ConnectionRefusedError, OSError)):
                    text = "Нет соединения. Проверь адрес и порт, доступ к сети хоста и разрешение брандмауэра."
                    if getattr(exc, "errno", None) in (48, 98, 10048):
                        text = "Порт комнаты занят. Закрой другую запущенную комнату."
                self.results.put((token, None, None, [], text, mode))
        threading.Thread(target=work, daemon=True).start()

    def find_city(self):
        if self.page in ('connecting','discovering'):
            return
        self.page,self.focus='discovering',None
        self.error=''
        self.connection_token+=1
        token=self.connection_token

        def work():
            try:
                rooms=discover_cities(PROTOCOL)
                error='' if rooms else 'Город не найден. Проверьте, что хост запустил онлайн и вы в одной сети.'
            except OSError:
                rooms=[]
                error='Не удалось выполнить поиск. Попробуй подключиться по адресу хоста.'
            self.results.put((token,None,None,rooms,error,'city_find'))

        threading.Thread(target=work,daemon=True,name='city-search').start()

    def city_room_list(self):
        self.backdrop()
        self.panel((376,144,688,620))
        self.text('НАЙДЕННЫЕ ГОРОДА',720,185,26,WHITE,True,'center')
        self.text('Выбери комнату',720,230,15,MUTED,align='center')
        start=self.city_room_page*6
        for index,room in enumerate(self.city_rooms[start:start+6],start):
            self.button((430,271+(index-start)*60,580,49),f'{room.name}   ·   {room.address}',f'city_pick_{index}',size=16)
        self.button((430,646,120,49),'НАЗАД','city_prev',enabled=start>0,size=14)
        self.button((560,646,320,49),'В ГЛАВНОЕ МЕНЮ','menu',size=14)
        self.button((890,646,120,49),'ДАЛЬШЕ','city_next',enabled=start+6<len(self.city_rooms),size=14)

    def disconnect(self):
        self.connection_token += 1
        if self.client:
            self.client.close()
        if self.server:
            self.server.close()
        self.client = self.server = self.state = None
        self.positions.clear()
        self.effects.clear()
        self.last_event = 0
        self.selected, self.spectating = 0, None
        self.aiming = None
        self.page, self.paused, self.focus = "menu", False, None
        self.city_rooms=[]

    def receive(self, dt):
        while not self.results.empty():
            token, server, client, addresses, error, mode = self.results.get_nowait()
            if token != self.connection_token:
                if client:
                    client.close()
                if server:
                    server.close()
                continue
            if error:
                self.page, self.error = "menu", error
            elif mode=='city_find':
                if len(addresses)==1:
                    self.page='menu'
                    self.address=addresses[0].address
                    self.connect('join')
                else:
                    self.city_rooms=addresses
                    self.city_room_page=0
                    self.page='city_rooms'
            else:
                self.server, self.client, self.addresses = server, client, addresses
                self.page = "game"
                if mode == "practice":
                    self.client.ready()
        if self.client and self.client.error:
            error = self.client.error
            self.disconnect()
            self.error = error
        if self.client:
            state = self.client.snapshot()
            if state:
                self.state = state
                for player in state["players"]:
                    current = self.positions.get(player["index"], (player["x"], player["y"]))
                    alpha = 1 - math.exp(-25 * dt)
                    if math.hypot(player["x"] - current[0], player["y"] - current[1]) > 240:
                        alpha = 1
                    self.positions[player["index"]] = (current[0] + (player["x"] - current[0]) * alpha,
                                                       current[1] + (player["y"] - current[1]) * alpha)
                for event in state["events"]:
                    if event["id"] > self.last_event:
                        self.last_event = event["id"]
                        if event["kind"] in ("hit", "card", "loot", "death", "duel", "blast", "escape", "spark", "confirm"):
                            self.effects.append(dict(event, born=time.monotonic()))
                        if event["kind"] != "loot" or event["owner"] == state["you"]:
                            self.sounds.play(event["kind"])
                self.effects = [e for e in self.effects if time.monotonic() - e["born"] < 1]

    def lobby(self):
        self.backdrop()
        state = self.state
        self.panel((330, 124, 780, 670))
        self.text(f"ЛОББИ / {len(state['players'])} МЕСТ", 370, 152, 30, WHITE, True)
        self.text("Пригласи друзей. Хост выбирает число ботов кнопками − / +.",370,198,17,MUTED)
        if self.server:
            address = f"{self.addresses[0] if self.addresses else '127.0.0.1'}:{self.server.port}"
        elif self.client:
            address = f"{self.client.host}:{self.client.port}"
        else:
            address = self.address or (self.addresses[0] if self.addresses else "127.0.0.1")
            if ":" not in address:
                address += f":{PORT}"
        self.panel((370, 238, 700, 53), (15, 24, 31))
        self.text("АДРЕС КОМНАТЫ", 389, 255, 12, MUTED, True)
        self.text(address, 1050, 249, 23, LIME, True, "right")
        for i, player in enumerate(state["players"]):
            y = 304 + i * 23
            self.panel((370, y, 700, 22), (27, 38, 47), None, 6)
            active=player.get('active',True)
            pg.draw.circle(self.canvas,PLAYER_COLORS[i] if active else LINE,(395,y+11),5)
            self.text(player['name'] if active else 'Свободное место',416,y+2,15,WHITE if active else MUTED,True)
            tag=('БОТ' if player['bot'] else ('ТЫ / ХОСТ' if i==state['you']==0 else ('ТЫ' if i==state['you'] else 'В СЕТИ'))) if active else 'ПУСТО'
            self.text(tag, 1050, y + 4, 11, MUTED, True, "right")
        humans = state.get("connected", 1)
        settings=state.get('settings',{'bots':MAX_BOTS,'bot_limit':MAX_BOTS})
        self.text(f"Людей: {humans} · Участников: {state.get('participants',len(state['players']))} / {len(state['players'])}",370,621,15,MUTED)
        self.text(f"БОТОВ: {settings['bots']}",800,621,14,LIME,True)
        self.button((946,612,53,34),'−','room_bots_minus',enabled=state['you']==0 and settings['bots']>0,size=20)
        self.button((1017,612,53,34),'+','room_bots_plus',enabled=state['you']==0 and settings['bots']<settings['bot_limit'],size=20)
        if state["you"] == 0:
            self.button((370, 658, 454, 58), "НАЧАТЬ МАТЧ  →", "ready", True)
        else:
            self.button((370, 658, 454, 58), "ХОСТ ЗАПУСКАЕТ МАТЧ", "ready", enabled=False)
        self.button((840, 658, 230, 58), "В МЕНЮ", "menu")
        self.text("Подключиться можно до старта. Если друг выйдет, его заменит бот.", 370, 744, 14, MUTED)
        if len(self.addresses) > 1:
            self.text("Другие IP: " + ", ".join(self.addresses[1:]), 370, 818, 14, MUTED)

    def world_view(self):
        state = self.state
        you = state["players"][state["you"]]
        target = you
        if not you["alive"]:
            alive = [p for p in state["players"] if p["alive"]]
            target = next((p for p in alive if p["index"] == self.spectating), alive[0] if alive else you)
        px, py = self.positions.get(target["index"], (target["x"], target["y"]))
        map_w,map_h=state.get('world_size',(WORLD_W,WORLD_H))
        cx = clamp(px - VIEW.w / 2, 0, map_w - VIEW.w)
        cy = clamp(py - VIEW.h / 2, 0, map_h - VIEW.h)
        self.camera = cx, cy
        s = self.world
        s.fill((23, 35, 40))
        for x in range(int(cx // 50) * 50, int(cx + VIEW.w + 50), 50):
            pg.draw.line(s, (30, 44, 47), (x - cx, 0), (x - cx, VIEW.h))
        for y in range(int(cy // 50) * 50, int(cy + VIEW.h + 50), 50):
            pg.draw.line(s, (30, 44, 47), (0, y - cy), (VIEW.w, y - cy))
        # Stable floor flecks, generated from coordinates rather than frame RNG.
        for i in range(500):
            x, y = (i * 277 + 73) % map_w - cx, (i * 157 + 45) % map_h - cy
            pg.draw.line(s, (37, 53, 51), (x, y), (x + 4, y + 2), 2)
        self.text("СЕКТОР  /  07", 48 - cx, 42 - cy, 26, (55, 73, 71), True, surface=s)
        for x, y, w, h in state["walls"]:
            rect = pg.Rect(round(x - cx), round(y - cy), w, h)
            pg.draw.rect(s, (12, 22, 28), rect.move(5, 7), border_radius=6)
            pg.draw.rect(s, (52, 69, 72), rect, border_radius=5)
            pg.draw.rect(s, (83, 104, 101), rect, 2, border_radius=5)
            pg.draw.line(s, (102, 122, 112), (rect.x + 7, rect.y + 5), (rect.right - 7, rect.y + 5), 2)
            for n in range(2):
                pg.draw.line(s, (133, 128, 83), (rect.x + 8 + n * 11, rect.bottom - 9), (rect.x + 13 + n * 11, rect.bottom - 4), 3)
        for loot in state["loot"]:
            x, y = loot["x"] - cx, loot["y"] - cy
            if not -20 < x < VIEW.w + 20 or not -20 < y < VIEW.h + 20:
                continue
            color = CARDS[loot["kind"]].color
            pg.draw.ellipse(s, (11, 23, 28), (x - 13, y + 8, 26, 8))
            bob = math.sin(state["time"] * 2.4 + loot["id"]) * 2
            rect = pg.Rect(round(x - 11), round(y - 14 + bob), 22, 28)
            pg.draw.rect(s, (32, 44, 49), rect, border_radius=4)
            pg.draw.rect(s, color, rect, 1, border_radius=4)
            self.icon(s, loot["kind"], (x, y + bob), 7, color, 2)
        zone = state["zone"]
        overlay = pg.Surface(VIEW.size, pg.SRCALPHA)
        overlay.fill((169, 70, 100, 75))
        pg.draw.circle(overlay, (0, 0, 0, 0), (round(zone["x"] - cx), round(zone["y"] - cy)), round(zone["radius"]))
        s.blit(overlay, (0, 0))
        pg.draw.circle(s, (218, 122, 150), (round(zone["x"] - cx), round(zone["y"] - cy)), round(zone["radius"]), 3)
        for shot in state.get("projectiles", []):
            x, y = shot["x"] - cx, shot["y"] - cy
            color = CARDS[shot["kind"]].color
            if shot["kind"] == "grenade":
                pg.draw.circle(s, color, (round(x), round(y)), 7)
                pg.draw.circle(s, color, (round(x), round(y)), round(12 + (1-shot["fuse"]) * 20), 1)
            else:
                speed = max(1, math.hypot(shot["vx"], shot["vy"]))
                pg.draw.line(s, color, (x-shot["vx"]/speed*19,y-shot["vy"]/speed*19), (x,y), 3)
                pg.draw.circle(s, WHITE, (round(x),round(y)), 2)
        for player in state["players"]:
            x, y = self.positions.get(player["index"], (player["x"], player["y"]))
            x, y = round(x - cx), round(y - cy)
            color = PLAYER_COLORS[player["index"]]
            if not player["alive"]:
                pg.draw.line(s, (116, 104, 104), (x - 7, y - 7), (x + 7, y + 7), 2)
                pg.draw.line(s, (116, 104, 104), (x - 7, y + 7), (x + 7, y - 7), 2)
                continue
            pg.draw.ellipse(s, (9, 20, 24), (x - 19, y + 11, 38, 15))
            if player["duel"] is not None:
                pg.draw.circle(s, (244, 203, 123), (x, y), 27, 2)
                self.text("ДУЭЛЬ", x, y - 51, 11, (244, 203, 123), True, "center", s)
            pg.draw.circle(s, (14, 25, 31), (x, y), 19)
            pg.draw.circle(s, color, (x, y), 15)
            pg.draw.circle(s, (36, 52, 55), (x, y), 10)
            angle = player["angle"]
            pg.draw.circle(s, color, (round(x + math.cos(angle) * 10), round(y + math.sin(angle) * 10)), 4)
            if player["index"] == state["you"]:
                pg.draw.circle(s, WHITE, (x, y), 22, 1)
            self.text("ТЫ" if player["index"] == state["you"] else player["name"], x, y + 29, 12, color, True, "center", s)
            pg.draw.rect(s, (12, 23, 28), (x - 22, y + 23, 44, 3))
            pg.draw.rect(s, color, (x - 22, y + 23, 44 * player["health"] / 100, 3))
        for effect in self.effects:
            age = time.monotonic() - effect["born"]
            x, y = effect["x"] - cx, effect["y"] - cy
            if effect["kind"] == "hit":
                self.text(f"−{effect.get('damage', 0)}", x, y - 32 - age * 35, 20, RED, True, "center", s)
            elif effect["kind"] == "loot":
                self.text("+ КАРТА", x, y - 20 - age * 35, 13, LIME, True, "center", s)
            elif effect["kind"] in ("duel", "death"):
                pg.draw.circle(s, RED if effect["kind"] == "death" else LIME, (round(x), round(y)), round(22 + age * 45), 2)
            elif effect["kind"] == "blast":
                pg.draw.circle(s, (249, 164, 118), (round(x), round(y)), max(1, round(effect["radius"] * min(1, age * 3))), 3)
            elif effect["kind"] == "escape":
                pg.draw.line(s, LIME, (x, y), (effect["tx"]-cx, effect["ty"]-cy), max(1, int(4-age*3)))
            elif effect["kind"] == "spark" and age < .3:
                pg.draw.circle(s, (243, 209, 149), (round(x), round(y)), round(3 + age*14), 1)
        self.canvas.blit(s, VIEW)
        pg.draw.rect(self.canvas, LINE, VIEW, 1, border_radius=3)
        if self.aiming and VIEW.collidepoint(self.mouse) and you["duel"] is None and you["alive"] and not self.paused:
            mx, my = self.mouse
            slot,identity=self.aiming
            color=CARDS[you['hand'][slot]['kind']].color if slot<len(you['hand']) and you['hand'][slot]['id']==identity else WHITE
            pg.draw.circle(self.canvas, color, (round(mx),round(my)), 11, 1)
            for dx, dy in ((-1,0),(1,0),(0,-1),(0,1)):
                pg.draw.line(self.canvas, color, (mx+dx*15,my+dy*15), (mx+dx*21,my+dy*21), 2)
            self.text("ЛКМ — ВЫСТРЕЛ   /   ПКМ — ОТМЕНА", VIEW.centerx, VIEW.y + 44, 12, color, True, "center")
        self.text(f"X {int(px):04}  /  Y {int(py):04}", VIEW.x + 14, VIEW.y + 12, 11, MUTED)
        if not you["alive"]:
            self.panel((VIEW.x + 220, VIEW.y + 16, 620, 40), (28, 37, 44), RED, 8)
            self.text("ТЫ ВЫБЫЛ  ·  НАБЛЮДЕНИЕ  ·  TAB — СМЕНИТЬ ИГРОКА", VIEW.centerx, VIEW.y + 28, 13, WHITE, True, "center")
        elif math.hypot(you["x"] - zone["x"], you["y"] - zone["y"]) > zone["radius"]:
            self.panel((VIEW.centerx - 230, VIEW.y + 16, 460, 40), (67, 34, 43), RED, 8)
            self.text("ТЫ ВНЕ ЗОНЫ — ТЕРЯЕШЬ ЗДОРОВЬЕ", VIEW.centerx, VIEW.y + 28, 14, RED, True, "center")
        for i, message in enumerate(state["feed"][:2]):
            self.text(message, VIEW.x + 14, VIEW.bottom - 45 + i * 19, 12, WHITE)

    def sidebar(self):
        state = self.state
        self.panel((1104, 116, 308, 570))
        alive = sum(p["alive"] for p in state["players"])
        self.text("ВЫЖИВШИЕ", 1124, 136, 14, MUTED, True)
        self.text(f"{alive} / {len(state['players'])}", 1392, 129, 25, LIME, True, "right")
        for i, player in enumerate(state["players"]):
            y = 174 + i * 18
            color = PLAYER_COLORS[i] if player["alive"] else (85, 95, 99)
            pg.draw.circle(self.canvas, color, (1130, y + 8), 4)
            label = player["name"]
            if i == state["you"]:
                label += "  / ТЫ"
            while self.font(13, True).size(label)[0] > 202:
                label = label[:-2].rstrip("…") + "…"
            self.text(label, 1145, y - 1, 13, color, True)
            tag = str(math.ceil(player["health"])) if player["alive"] else "ВЫБЫЛ"
            self.text(tag, 1390, y, 11, MUTED, align="right")
            pg.draw.rect(self.canvas, (37, 50, 57), (1145, y + 17, 245, 2), border_radius=1)
            pg.draw.rect(self.canvas, color, (1145, y + 17, 245 * player["health"] / 100, 2), border_radius=1)
        pg.draw.line(self.canvas, LINE, (1124, 414), (1392, 414))
        elapsed = state["elapsed"]
        label = f"ЗОНА ЧЕРЕЗ {max(0, math.ceil(ZONE_DELAY - elapsed))} С" if elapsed < ZONE_DELAY else "ЗОНА СУЖАЕТСЯ"
        self.text(label, 1124, 431, 12, RED, True)
        self.text(f"{int(elapsed) // 60:02}:{int(elapsed) % 60:02}", 1392, 427, 18, WHITE, True, "right")
        mini = pg.Rect(1124, 469, 268, 151)
        pg.draw.rect(self.canvas, (13, 23, 29), mini, border_radius=5)
        map_w,map_h=state.get('world_size',(WORLD_W,WORLD_H))
        scale = min(mini.w / map_w, mini.h / map_h)
        clip = self.canvas.get_clip()
        self.canvas.set_clip(mini)
        zone = state["zone"]
        pg.draw.circle(self.canvas, (83, 115, 95), (round(mini.x + zone["x"] * scale), round(mini.y + zone["y"] * scale)), round(zone["radius"] * scale), 1)
        for x, y, w, h in state["walls"]:
            pg.draw.rect(self.canvas, (43, 61, 65), (mini.x+x*scale, mini.y+y*scale, max(2,w*scale), max(2,h*scale)))
        for player in state["players"]:
            if player["alive"]:
                pos = round(mini.x + player["x"] * scale), round(mini.y + player["y"] * scale)
                pg.draw.circle(self.canvas, PLAYER_COLORS[player["index"]], pos, 4 if player["index"] == state["you"] else 3)
        self.canvas.set_clip(clip)
        self.text("КАРТА МЕСТНОСТИ / БЕЗОПАСНЫЙ КРУГ", 1124, 637, 10, MUTED)
        self.text("Розовая область наносит урон даже в дуэли.", 1124, 660, 11, MUTED)

    def hand(self):
        state = self.state
        you = state["players"][state["you"]]
        hand = you["hand"]
        if self.aiming:
            slot,identity=self.aiming
            if slot>=len(hand) or hand[slot]['id']!=identity or you['duel'] is not None or not you['alive']:
                self.aiming = None
        self.selected = clamp(self.selected, 0, max(0, len(hand) - 1))
        self.text(f"ТВОИ КАРТЫ   {len(hand)} / {MAX_HAND}", 28, 704, 12, MUTED, True)
        self.text("ПКМ / Q — СБРОСИТЬ ВЫБРАННУЮ", 1084, 704, 11, MUTED, align="right")
        self.card_rects = []
        duel = next((d for d in state["duels"] if d["id"] == you["duel"]), None)
        for i in range(MAX_HAND):
            x, y = 28 + i * 132, 730
            rect = pg.Rect(x, y, 124, 131)
            if i >= len(hand):
                self.panel(rect, (16, 25, 33), (35, 46, 54), 10)
                self.text("+", rect.centerx, y + 42, 28, (48, 63, 69), align="center")
                continue
            instance=hand[i]
            card=CARDS[instance['kind']]
            hover = rect.collidepoint(self.mouse) and not self.paused
            if hover:
                self.selected = i
                rect.y -= 5
            usable = you["alive"] and ((duel and duel["turn"] == state["you"] and card.kind != "adrenaline")
                                         or (not duel and (card.category in ("ranged", "survival") or (card.category == "heal" and you["health"] < 100))))
            armed=self.aiming==(i,instance['id'])
            self.panel(rect, (42, 49, 44) if armed else ((30, 43, 49) if usable else (23, 32, 41)), card.color if hover or self.selected == i or armed else LINE, 10)
            self.text(str(i + 1), x + 11, rect.y + 9, 12, card.color, True)
            self.text(str(instance['power']),rect.right-10,rect.y+9,15,card.color,True,'right')
            self.icon(self.canvas, card.kind, (rect.centerx, rect.y + 54), 19, card.color, 3)
            self.text(card.name, rect.centerx, rect.y + 88, 14, WHITE, True, "center")
            label = "ПРИЦЕЛ ВКЛ" if armed else ("ПРИЦЕЛИТЬСЯ" if card.kind in RANGED and not duel else ("СЫГРАТЬ" if usable else "В ДУЭЛИ"))
            if card.kind == "adrenaline" and duel:
                label = "ВНЕ ДУЭЛИ"
            elif card.category == "heal" and you["health"] >= 100:
                label = "HP ПОЛНОЕ"
            elif duel and duel["turn"] != state["you"]:
                label = "ЧУЖОЙ ХОД"
            self.text(label, rect.centerx, rect.y + 112, 9, card.color if usable else MUTED, align="center")
            self.card_rects.append((rect, i))
        self.panel((1104, 704, 308, 157))
        self.text("КАРТА В РУКЕ", 1124, 719, 11, MUTED, True)
        if hand:
            card=CARDS[hand[self.selected]['kind']]
            self.text(card.name, 1124, 743, 21, card.color, True)
            self.wrap(card.description, 1124, 778, 268, 14, WHITE, 23)
        else:
            self.wrap("Рука пуста. Ищи карты на земле. В дуэли можно пропустить ход.", 1124, 750, 265, 15, WHITE, 24)

    def duel_overlay(self, duel):
        state = self.state
        you = state["players"][state["you"]]
        enemy_index = duel["b"] if duel["a"] == state["you"] else duel["a"]
        enemy = state["players"][enemy_index]
        shade = pg.Surface((WIDTH, 590), pg.SRCALPHA)
        shade.fill((5, 10, 16, 168))
        self.canvas.blit(shade, (0, 105))
        self.panel((154, 145, 1132, 515), (19, 29, 38), (95, 113, 91), 18)
        self.text("КАРТОЧНАЯ ДУЭЛЬ", 190, 171, 31, WHITE, True)
        my_turn = duel["turn"] == state["you"]
        self.text("ТВОЙ ХОД" if my_turn else "ХОД СОПЕРНИКА", 1248, 178, 17, LIME if my_turn else RED, True, "right")
        self.text(f"{math.ceil(duel['timer'])} СЕК", 1248, 207, 13, MUTED, align="right")
        for player, x, color in ((you, 204, PLAYER_COLORS[state["you"]]), (enemy, 854, PLAYER_COLORS[enemy_index])):
            self.text("ТЫ" if player == you else "ПРОТИВНИК", x, 246, 11, MUTED, True)
            self.text(player["name"], x, 269, 25, color, True)
            self.text(f"{math.ceil(player['health'])} HP", x, 309, 31, WHITE, True)
            self.text(f"БРОНЯ {player['shield']}   /   КАРТ {player['hand_count']}", x, 356, 12, MUTED, True)
            pg.draw.rect(self.canvas, (39, 52, 60), (x, 345, 330, 5), border_radius=2)
            pg.draw.rect(self.canvas, color, (x, 345, 330 * player["health"] / 100, 5), border_radius=2)
        self.text("VS", 720, 282, 41, (94, 115, 115), True, "center")
        pg.draw.line(self.canvas, LINE, (194, 397), (1246, 397))
        for i, message in enumerate(duel["log"][-4:]):
            self.text(message, 204, 416 + i * 28, 15, WHITE if i == len(duel["log"][-4:]) - 1 else MUTED)
        self.text("Выбери карту внизу или нажми 1–8.", 204, 558, 17, LIME if my_turn else MUTED)
        self.text("Зона продолжает сужаться. Остальные игроки свободны.", 204, 598, 13, RED)
        self.button((930, 554, 310, 53), "ПРОПУСТИТЬ / −8 HP", "pass", enabled=my_turn, size=15)
        self.button((930, 615, 310, 31), "F · ОТСТУПИТЬ: −20 HP, −1 КАРТА", "flee",
                    enabled=my_turn and you["health"] > FLEE_COST, size=11)

    def game(self):
        state = self.state
        self.canvas.fill(BG)
        you = state["players"][state["you"]]
        self.text("ПОСЛЕДНЯЯ КАРТА", 28, 22, 27, WHITE, True)
        self.text("BATTLE ROYALE  /  НАЙДИ КАРТЫ. ОСТАНЬСЯ ПОСЛЕДНИМ.", 30, 66, 11, MUTED)
        self.text(you["name"], 655, 22, 16, PLAYER_COLORS[state["you"]], True)
        self.text(f"{math.ceil(you['health'])} HP", 984, 20, 24, WHITE, True, "right")
        pg.draw.rect(self.canvas, (35, 48, 53), (655, 55, 329, 6), border_radius=3)
        pg.draw.rect(self.canvas, PLAYER_COLORS[state["you"]], (655, 55, 329 * you["health"] / 100, 6), border_radius=3)
        ping = self.client.ping if self.client else 0
        self.text(f"LAN  {ping} MS", 1104, 30, 12, LIME, True)
        self.button((1307, 24, 105, 41), "МЕНЮ", "pause", size=13)
        pg.draw.line(self.canvas, LINE, (28, 94), (1412, 94))
        self.world_view()
        self.sidebar()
        self.hand()
        self.text("WASD — ИДТИ   1–8 — КАРТЫ   ЛКМ — ВЫСТРЕЛ   Q — СБРОС   F — ОТСТУПИТЬ   TAB — НАБЛЮДЕНИЕ", 28, 881, 10, MUTED)
        self.text(f"M — ЗВУК {'ВКЛ' if self.sounds.enabled else 'ВЫКЛ'}    F11 — ЭКРАН", 1412, 881, 11, MUTED, align="right")
        if you.get("notice"):
            self.text(you["notice"], 556, 661, 14, LIME, True, "center")
        duel = next((d for d in state["duels"] if d["id"] == you["duel"]), None)
        if duel and state["phase"] == "playing":
            self.duel_overlay(duel)
        if state["phase"] == "countdown":
            self.modal("АРЕНА ГОТОВА", str(math.ceil(state["countdown"])), "Подбирай карты, подходя к ним. Дуэль начинается при сближении.")
        elif state["phase"] == "game_over":
            self.buttons = []
            title = "ТЫ ПОБЕДИЛ!" if state["winner"] == state["you"] else "МАТЧ ЗАВЕРШЁН"
            self.modal(title, "ПОСЛЕДНИЙ ВЫЖИВШИЙ", state["result"], result=True)
        if self.paused:
            self.buttons = []
            self.modal("МЕНЮ МАТЧА", "ИГРА ПРОДОЛЖАЕТСЯ", "Пока меню открыто, твой персонаж стоит на месте.")
            self.button((478, 501, 484, 54), "ПРОДОЛЖИТЬ", "pause", True)
            self.button((478, 570, 484, 49), "ВЫЙТИ В ГЛАВНОЕ МЕНЮ", "menu")

    def modal(self, title, big, subtitle, result=False):
        shade = pg.Surface((WIDTH, 590), pg.SRCALPHA)
        shade.fill((4, 9, 15, 176))
        self.canvas.blit(shade, (0, 105))
        self.panel((428, 206, 584, 435), PANEL, LINE, 18)
        self.text(title, 720, 239, 29, LIME, True, "center")
        self.text(big, 720, 305, 19 if len(big) > 10 else 72, WHITE, True, "center")
        self.wrap(subtitle, 478, 419, 484, 17, WHITE, 25)
        if result:
            if self.state["you"] == 0:
                self.button((478, 501, 484, 54), "ЕЩЁ МАТЧ / НОВАЯ КАРТА", "ready", True)
            else:
                self.text("Следующий матч запускает хост.", 720, 510, 16, MUTED, align="center")
            self.button((478, 570, 484, 49), "В ГЛАВНОЕ МЕНЮ", "menu")

    def trigger(self, action):
        if action in ("host", "join", "practice", "city_host"):
            self.connect(action)
        elif action=='city_find':
            self.find_city()
        elif action.startswith('city_pick_'):
            self.address=self.city_rooms[int(action.removeprefix('city_pick_'))].address
            self.connect('join')
        elif action in ('city_prev','city_next'):
            self.city_room_page+=1 if action=='city_next' else -1
        elif action == "menu":
            self.disconnect()
        elif action == "ready" and self.client:
            self.client.ready()
        elif action == "pause":
            self.paused = not self.paused
        elif action in ("pass", "flee") and self.client:
            self.client.action(action, 0)
        elif action in ('menu_bots_minus','menu_bots_plus'):
            self.bot_count=max(0,min(MAX_BOTS,self.bot_count+(1 if action.endswith('plus') else -1)))
        elif action in ('room_bots_minus','room_bots_plus') and self.client and self.state:
            value=self.state.get('settings',{}).get('bots',0)+(1 if action.endswith('plus') else -1)
            self.client.configure_bots(value)

    def choose_card(self, slot):
        if not self.client or not self.state or self.state["phase"] != "playing":
            return
        you = self.state["players"][self.state["you"]]
        hand = you["hand"]
        if not 0 <= slot < len(hand):
            return
        self.selected = slot
        instance=hand[slot]
        if instance['kind'] in RANGED and you['duel'] is None and you['alive']:
            self.aiming=None if self.aiming==(slot,instance['id']) else (slot,instance['id'])
        else:
            self.aiming = None
            self.client.action('card',slot,expected=instance['id'])

    def shoot_at(self, point):
        if not self.aiming or not self.client or not self.state:
            return
        you = self.state["players"][self.state["you"]]
        slot,identity=self.aiming
        if you['alive'] and you['duel'] is None and slot<len(you['hand']) and you['hand'][slot]['id']==identity:
            wx, wy = point[0]-VIEW.x+self.camera[0], point[1]-VIEW.y+self.camera[1]
            angle = math.atan2(wy-you["y"], wx-you["x"])
            self.client.action('card',slot,angle=angle,expected=identity)
        self.aiming = None

    def logical_mouse(self, pos):
        ww, wh = self.window.get_size()
        scale = min(ww / WIDTH, wh / HEIGHT)
        return ((pos[0] - (ww - WIDTH * scale) / 2) / scale,
                (pos[1] - (wh - HEIGHT * scale) / 2) / scale)

    def drop_card(self,slot):
        if not self.client or not self.state:return
        hand=self.state['players'][self.state['you']]['hand']
        if 0<=slot<len(hand):self.client.action('drop',slot,expected=hand[slot]['id'])

    def paste(self):
        try:
            if hasattr(pg.scrap, "get_text"):
                return pg.scrap.get_text()
            if not pg.scrap.get_init():
                pg.scrap.init()
            return (pg.scrap.get(pg.SCRAP_TEXT) or b"").decode("utf-8").rstrip("\x00")
        except (pg.error, UnicodeError):
            return ""

    def insert(self, value):
        if self.focus:
            current = "" if self.select_all else (self.name if self.focus == "name" else self.address)
            value = "".join(c for c in value if c.isprintable())
            limit = 18 if self.focus == "name" else 48
            if self.focus == "name":
                self.name = (current + value)[:limit]
            else:
                self.address = (current + value)[:limit]
            self.select_all = False

    def events(self):
        for event in pg.event.get():
            if event.type == pg.QUIT:
                self.running = False
            elif event.type == pg.TEXTINPUT and self.page == "menu":
                self.insert(event.text)
            elif event.type == pg.MOUSEMOTION:
                self.mouse = self.logical_mouse(event.pos)
            elif event.type == pg.MOUSEBUTTONDOWN:
                self.mouse = self.logical_mouse(event.pos)
                if event.button == 1:
                    field = next((key for key, rect in self.fields.items() if rect.collidepoint(self.mouse)), None)
                    if self.page == "menu":
                        self.focus, self.select_all = field, False
                    clicked = next((action for rect, action in reversed(self.buttons) if rect.collidepoint(self.mouse)), None)
                    if clicked:
                        self.trigger(clicked)
                    elif self.client and not self.paused and self.state and self.state["phase"] == "playing":
                        card = next((slot for rect, slot in self.card_rects if rect.collidepoint(self.mouse)), None)
                        if card is not None:
                            self.choose_card(card)
                        elif VIEW.collidepoint(self.mouse):
                            self.shoot_at(self.mouse)
                elif event.button == 3 and self.client and not self.paused:
                    if self.aiming:
                        self.aiming = None
                    else:
                        self.drop_card(self.selected)
            elif event.type == pg.KEYDOWN:
                if event.key == pg.K_F11:
                    self.fullscreen = not self.fullscreen
                    self.window = pg.display.set_mode((0, 0) if self.fullscreen else (1280, 800), pg.FULLSCREEN if self.fullscreen else pg.RESIZABLE)
                elif event.key == pg.K_ESCAPE:
                    if self.page in ('connecting','discovering','city_rooms'):
                        self.disconnect()
                    elif self.page == "game":
                        if self.state and self.state["phase"] == "waiting":
                            self.disconnect()
                        else:
                            self.paused = not self.paused
                    else:
                        self.focus = None
                elif self.page == "menu" and self.focus:
                    mod = event.mod & (pg.KMOD_CTRL | pg.KMOD_META)
                    if event.key == pg.K_BACKSPACE:
                        current = self.name if self.focus == "name" else self.address
                        if self.focus == "name":
                            self.name = "" if self.select_all else current[:-1]
                        else:
                            self.address = "" if self.select_all else current[:-1]
                        self.select_all = False
                    elif mod and event.key == pg.K_a:
                        self.select_all = True
                    elif mod and event.key == pg.K_v:
                        self.insert(self.paste())
                    elif event.key == pg.K_TAB:
                        self.focus = "address" if self.focus == "name" else "name"
                    elif event.key == pg.K_RETURN:
                        self.connect("join" if self.focus == "address" else "host")
                elif event.key == pg.K_m:
                    self.sounds.enabled = not self.sounds.enabled
                elif self.client and not self.paused:
                    if pg.K_1 <= event.key <= pg.K_8:
                        self.choose_card(event.key - pg.K_1)
                    elif event.key == pg.K_q:
                        self.aiming = None
                        self.drop_card(self.selected)
                    elif event.key == pg.K_f:
                        self.client.action("flee", 0)
                    elif event.key == pg.K_SPACE:
                        self.client.action("pass", 0)
                    elif event.key == pg.K_RETURN and self.state and self.state["phase"] in ("waiting", "game_over"):
                        self.client.ready()
                    elif event.key == pg.K_TAB and self.state:
                        alive = [p["index"] for p in self.state["players"] if p["alive"]]
                        if alive:
                            i = alive.index(self.spectating) if self.spectating in alive else -1
                            self.spectating = alive[(i + 1) % len(alive)]

    def send_controls(self):
        if not self.client:
            return
        keys = pg.key.get_pressed()
        dx = int(keys[pg.K_d] or keys[pg.K_RIGHT]) - int(keys[pg.K_a] or keys[pg.K_LEFT])
        dy = int(keys[pg.K_s] or keys[pg.K_DOWN]) - int(keys[pg.K_w] or keys[pg.K_UP])
        if self.paused or not pg.key.get_focused():
            dx = dy = 0
        angle = math.atan2(dy, dx) if dx or dy else (self.state["players"][self.state["you"]]["angle"] if self.state else 0)
        if self.aiming and self.state:
            you = self.state["players"][self.state["you"]]
            wx, wy = self.mouse[0]-VIEW.x+self.camera[0], self.mouse[1]-VIEW.y+self.camera[1]
            angle = math.atan2(wy-you["y"], wx-you["x"])
        self.client.input(dx, dy, angle)

    def draw(self):
        self.buttons, self.fields = [], {}
        if self.page in ('menu','connecting','discovering'):
            self.menu()
            if self.page == "connecting":
                self.buttons = []
                self.modal("ПОДКЛЮЧЕНИЕ", "СОЕДИНЯЕМ НОУТБУКИ", "Подожди несколько секунд. ESC — отмена.")
            elif self.page=='discovering':
                self.buttons=[]
                self.modal('СЕТЕВОЙ ГОРОД','ПОИСК КОМНАТ','Ищем город в локальной сети. ESC — отмена.')
        elif self.page=='city_rooms':
            self.city_room_list()
        elif self.state:
            if self.state["phase"] == "waiting":
                self.lobby()
            else:
                self.game()
        else:
            self.backdrop()
            self.text("Получаем состояние комнаты…", 720, 420, 25, LIME, align="center")

    def present(self):
        ww, wh = self.window.get_size()
        scale = min(ww / WIDTH, wh / HEIGHT)
        size = max(1, int(WIDTH * scale)), max(1, int(HEIGHT * scale))
        image = pg.transform.smoothscale(self.canvas, size)
        self.window.fill((4, 8, 13))
        self.window.blit(image, ((ww - size[0]) // 2, (wh - size[1]) // 2))
        pg.display.flip()

    def run(self):
        try:
            while self.running:
                dt = min(self.clock.tick(60) / 1000, .05)
                self.events()
                self.receive(dt)
                self.send_controls()
                self.draw()
                self.present()
        finally:
            self.disconnect()
            # Drain late connection results before closing the display.
            while not self.results.empty():
                _, server, client, _, _, _ = self.results.get_nowait()
                if client:
                    client.close()
                if server:
                    server.close()
            pg.quit()

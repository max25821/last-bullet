"""Reuse the tested card interface as an RGBA overlay on the 3D renderer."""

from collections import deque
import math
import os
import sys
import subprocess
import time
os.environ['SDL_VIDEODRIVER']='dummy'
import pygame as pg

from .cards import CARDS,MAX_HAND,RANGED,describe
from .expansion import CHEST_CAPACITY
from .ui import App, BG, HEIGHT, LIME, LINE, MUTED, RED, VIEW, WHITE, WIDTH,PLAYER_COLORS
from .engine import MAX_BOTS,WORLD_W,WORLD_H
from . import terrain


class HUD(App):
    def __init__(self,controller):
        super().__init__((WIDTH,HEIGHT))
        self.canvas=pg.Surface((WIDTH,HEIGHT),pg.SRCALPHA)
        self.controller=controller
        self.transfer_buttons = []
        self.last_card_click = None
        self.notices=deque(maxlen=3);self.notice_seen=set();self.last_notice="";self.drag=None;self.inventory_cards=[];self.open_chest=None

    def logical_mouse(self,pos):
        # Panda3D already maps its real window pointer to logical HUD pixels.
        return pos

    def trigger(self,action):
        if action=='freeworld':self.controller.start_freeworld()
        elif action in ('blackjack_hit','blackjack_stand','blackjack_close'):
            game=self.state.get('blackjack') if self.state else None
            if self.client and game:self.client.action(action,expected=game['turn'])
        else:super().trigger(action)

    def present(self):
        pass

    def paste(self):
        # The invisible SDL window cannot own an OS clipboard. Read it only on
        # the user's explicit paste shortcut in a name/address field.
        try:
            if sys.platform=='darwin':
                result=subprocess.run(['pbpaste'],capture_output=True,text=True,timeout=2)
                return result.stdout if result.returncode==0 else ''
            if sys.platform=='win32':
                import ctypes
                from ctypes import wintypes
                user=ctypes.WinDLL('user32',use_last_error=True)
                kernel=ctypes.WinDLL('kernel32',use_last_error=True)
                user.GetClipboardData.argtypes=[wintypes.UINT]
                user.GetClipboardData.restype=wintypes.HANDLE
                kernel.GlobalLock.argtypes=[wintypes.HANDLE]
                kernel.GlobalLock.restype=ctypes.c_void_p
                kernel.GlobalUnlock.argtypes=[wintypes.HANDLE]
                if not user.OpenClipboard(None):return ''
                try:
                    handle=user.GetClipboardData(13)  # CF_UNICODETEXT
                    if not handle:return ''
                    pointer=kernel.GlobalLock(handle)
                    if not pointer:return ''
                    try:return ctypes.wstring_at(pointer)
                    finally:kernel.GlobalUnlock(handle)
                finally:user.CloseClipboard()
        except (OSError,subprocess.SubprocessError):
            return ''
        return super().paste()

    def backdrop(self):
        super().backdrop()
        self.panel((748,28,106,31),(40,56,45),None,6)
        self.text('CARDS 3D',801,36,11,LIME,True,'center')

    def armed_card(self):
        if not self.aiming or not self.state:return None
        you=self.state['players'][self.state['you']]
        slot,identity=self.aiming
        if slot<len(you['hand']) and you['hand'][slot]['id']==identity:return you['hand'][slot]
        return None

    def hint(self,text):
        self.local_notice=(text,time.monotonic()+2.3)

    def choose_card(self,slot):
        if not self.client or not self.state or self.state['phase']!='playing':return
        you=self.state['players'][self.state['you']]
        if not 0<=slot<len(you['hand']):return
        self.selected=slot
        card=you['hand'][slot]
        if card['kind'] in RANGED and you['duel'] is None and you['alive']:
            self.aiming=None if self.aiming==(slot,card['id']) else (slot,card['id'])
        else:
            self.aiming=None
            self.client.action('card',slot,expected=card['id'])

    def hand(self):
        you=self.state['players'][self.state['you']]
        hand=you['hand']
        self.selected=max(0,min(self.selected,max(0,len(hand)-1)))
        if self.aiming:
            if self.armed_card() is None or you['duel'] is not None or not you['alive']:self.aiming=None
        self.card_rects=[]
        start=346
        for slot in range(8):
            rect=pg.Rect(start+slot*94,801,86,77)
            if slot>=len(hand):
                self.panel(rect,(18,28,38,165),(63,79,91,180),8)
                self.text(str(slot+1),rect.x+7,rect.y+5,10,MUTED)
                continue
            instance=hand[slot]
            card=CARDS[instance['kind']]
            hover=not self.controller.mouse_locked and rect.collidepoint(self.mouse)
            if hover:self.selected=slot
            armed=self.aiming==(slot,instance['id'])
            self.panel(rect,(40,50,54,225) if armed else (18,29,39,205),card.color if armed or hover or slot==self.selected else (81,100,109,190),8)
            self.text(str(slot+1),rect.x+7,rect.y+4,10,card.color,True)
            self.text(str(instance['power']),rect.right-7,rect.y+4,12,card.color,True,'right')
            self.icon(self.canvas,card.kind,(rect.centerx,rect.y+34),14,card.color,2)
            self.text(card.name,rect.centerx,rect.y+57,9,WHITE,True,'center')
            self.card_rects.append((rect,slot))

    def game(self):
        if self.state.get('mode')=='freeworld':
            self.freeworld_game()
            return
        self.canvas.fill((0,0,0,0))
        state=self.state
        you=state['players'][state['you']]
        self.panel((26,23,255,57),(13,24,36,175),None,8)
        self.text('ПОСЛЕДНЯЯ КАРТА / ДУЭЛИ',39,31,14,LIME,True)
        self.text(f'{getattr(self,"fps",60):.0f} FPS   ·   LAN {self.client.ping if self.client else 0} ms',39,56,11,WHITE)
        alive=sum(p['alive'] for p in state['players'])
        self.panel((574,23,292,42),(13,24,36,165),None,9)
        elapsed=int(state['elapsed'])
        label='ИССЛЕДОВАНИЕ' if state.get('sandbox') else f'В ЖИВЫХ  {alive}'
        self.text(f'{label} / {elapsed//60:02}:{elapsed%60:02}',720,34,16,WHITE,True,'center')
        mini=pg.Rect(1194,24,220,166)
        map_w,map_h=state.get('world_size',(WORLD_W,WORLD_H))
        self.panel(mini,(19,35,44,205),(109,143,149,160),9)
        scale=min((mini.w-10)/map_w,(mini.h-10)/map_h)
        origin=mini.x+5,mini.y+5
        clip=self.canvas.get_clip();self.canvas.set_clip(mini.inflate(-6,-6))
        zone=state['zone']
        pg.draw.circle(self.canvas,(236,157,195),(round(origin[0]+zone['x']*scale),round(origin[1]+zone['y']*scale)),round(zone['radius']*scale),1)
        if state.get('arena_layout') == terrain.LAYOUT:
            for x,y,w,h in terrain.ROADS:
                pg.draw.rect(self.canvas,(105,97,80),(origin[0]+x*scale,origin[1]+y*scale,w*scale,h*scale))
            for tile in terrain.RIVER_TILES:
                pg.draw.polygon(self.canvas,(47,121,152),[(origin[0]+x*scale,origin[1]+y*scale) for x,y in tile])
            for x,y,w,h in terrain.BRIDGES:
                pg.draw.rect(self.canvas,(204,152,91),(origin[0]+x*scale,origin[1]+y*scale,w*scale,h*scale))
        heights = state.get('wall_heights', ())
        for i,(x,y,w,h) in enumerate(state['walls']):
            color = (182,158,88) if heights and heights[i]<280 else (77,103,105)
            pg.draw.rect(self.canvas,color,(origin[0]+x*scale,origin[1]+y*scale,max(1,w*scale),max(1,h*scale)))
        for p in state['players']:
            if p['alive'] and (p['index']==state['you'] or math.hypot(p['x']-you['x'],p['y']-you['y'])<(2000 if you.get('radar',0)>0 else 650)):
                pg.draw.circle(self.canvas,PLAYER_COLORS[p['index']],(round(origin[0]+p['x']*scale),round(origin[1]+p['y']*scale)),3 if p['index']==state['you'] else 2)
        for box in state.get('chests',[]):
            if 'lands_at' in box and box['count']:
                x = round(origin[0] + box['x'] * scale)
                y = round(origin[1] + box['y'] * scale)
                pg.draw.polygon(self.canvas,(255,145,55),[(x,y-5),(x+5,y),(x,y+5),(x-5,y)])
            elif box['count'] and (you.get('radar',0)>0 or math.hypot(box['x']-you['x'],box['y']-you['y'])<650):
                pg.draw.rect(self.canvas,(232,190,102),(origin[0]+box['x']*scale-2,origin[1]+box['y']*scale-2,4,4))
        if you.get('radar',0)>0:
            for item in state['loot']:
                if math.hypot(item['x']-you['x'],item['y']-you['y'])<2000:pg.draw.circle(self.canvas,LIME,(round(origin[0]+item['x']*scale),round(origin[1]+item['y']*scale)),2)
        self.canvas.set_clip(clip)
        zone_label='СВОБОДНАЯ КАРТА' if state.get('sandbox') else ('ЗОНА СУЖАЕТСЯ' if state['elapsed']>=25 else 'ДО ЗОНЫ '+str(max(0,25-int(state['elapsed'])))+' С')
        self.text(zone_label,1304,175,11,WHITE,True,'center')
        # Health, armor, stamina and weapon are separate from the consumables.
        self.panel((25,685,294,121),(13,24,36,185),None,10)
        self.text(you['name'],40,697,13,WHITE,True)
        self.text(f'{math.ceil(you["health"])} HP',302,693,21,WHITE,True,'right')
        pg.draw.rect(self.canvas,(40,64,61),(40,728,263,14),border_radius=4)
        pg.draw.rect(self.canvas,LIME,(40,728,263*you['health']/100,14),border_radius=4)
        pg.draw.rect(self.canvas,(35,56,77),(40,749,263,10),border_radius=3)
        pg.draw.rect(self.canvas,(91,186,248),(40,749,263*you['shield']/70,10),border_radius=3)
        self.text(f'БРОНЯ  {you["shield"]}',40,769,10,(150,209,246),True)
        pg.draw.rect(self.canvas,(45,57,64),(159,772,143,5),border_radius=2)
        pg.draw.rect(self.canvas,WHITE,(159,772,143*you.get('stamina',100)/100,5),border_radius=2)
        self.panel((1127,688,287,106),(13,24,36,185),None,10)
        armed=self.armed_card()
        if self.aiming and armed is None:self.aiming=None
        weapon=CARDS[armed['kind']].name if armed else 'КАРТОЧНАЯ ДУЭЛЬ'
        self.text(weapon,1395,700,15,WHITE,True,'right')
        number=str(armed['power']) if armed else str(you['hand_count'])
        self.text(number,1330,721,43,WHITE,True,'right')
        self.text('УРОН' if armed else '/ 8 КАРТ',1394,747,12,MUTED,True,'right')
        caption='ЛКМ — ПРИМЕНИТЬ КАРТУ' if armed else 'E — ЯЩИК / СБЛИЖЕНИЕ — ДУЭЛЬ'
        self.text(caption,1395,777,10,WHITE,align='right')
        self.hand()
        self.text('WASD — ИДТИ  SHIFT — СПРИНТ  SPACE — ПРЫЖОК  СБЛИЖЕНИЕ — ДУЭЛЬ',26,879,10,WHITE)
        self.text('1–8 — КАРТЫ  TAB — ИНВЕНТАРЬ / E — ЯЩИК  0 — УБРАТЬ ОРУЖИЕ  ESC — МЕНЮ',1414,879,10,WHITE,align='right')
        if self.controller.is_roaming() and armed:
            cx,cy=WIDTH//2,HEIGHT//2
            color=RED if getattr(self,'target_enemy',None) is not None else WHITE
            gap=5 if self.controller.ads else 9
            for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
                pg.draw.line(self.canvas,color,(cx+dx*gap,cy+dy*gap),(cx+dx*(gap+7),cy+dy*(gap+7)),2)
            pg.draw.circle(self.canvas,color,(cx,cy),1)
            confirmed=next((e for e in reversed(self.effects) if e['kind']=='confirm' and e['owner']==state['you'] and time.monotonic()-e['born']<.2),None)
            if confirmed:
                for dx,dy in ((-1,-1),(-1,1),(1,-1),(1,1)):
                    pg.draw.line(self.canvas,(255,211,111) if confirmed.get('head') else WHITE,(cx+dx*5,cy+dy*5),(cx+dx*12,cy+dy*12),2)
        distance=math.hypot(you['x']-zone['x'],you['y']-zone['y'])
        if distance>zone['radius'] and you['alive']:
            self.panel((490,95,460,38),(80,27,49,210),None,7)
            self.text('ВЕРНИСЬ В ЗОНУ — ТЕРЯЕШЬ HP',720,105,15,RED,True,'center')
        self.notifications(state, ['Вне зоны: теряешь HP'] if distance>zone['radius'] and you['alive'] else [])
        duel=next((d for d in state['duels'] if d['id']==you['duel']),None)
        if duel:self.duel_overlay(duel)
        if self.controller.inventory and state['phase']=='playing':self.inventory_view(you)
        if self.armed_card() and self.armed_card()['kind']=='airstrike':self.strike_map()
        if state['phase']=='countdown':self.modal('ГОТОВЬСЯ',str(math.ceil(state['countdown'])),'WASD — движение · Shift — спринт · Пробел — прыжок')
        if state['phase']=='game_over':
            self.buttons=[]
            self.modal('ТЫ ПОБЕДИЛ!' if state['winner']==state['you'] else 'МАТЧ ЗАВЕРШЁН','ПОСЛЕДНИЙ ВЫЖИВШИЙ',state['result'],result=True)
            settings=state.get('settings',{'bots':0,'bot_limit':MAX_BOTS})
            self.text(f'БОТОВ В СЛЕДУЮЩЕМ МАТЧЕ: {settings["bots"]}',478,469,12,LIME,True)
            self.button((814,460,50,30),'−','room_bots_minus',enabled=state['you']==0 and settings['bots']>0,size=18)
            self.button((882,460,50,30),'+','room_bots_plus',enabled=state['you']==0 and settings['bots']<settings['bot_limit'],size=18)
        if self.paused:
            self.buttons=[]
            self.modal('МЕНЮ МАТЧА','ИГРА ПРОДОЛЖАЕТСЯ','Мышь свободна. Esc — вернуться в игру.')
            self.button((478,501,484,54),'ПРОДОЛЖИТЬ','pause',True)
            self.button((478,570,484,49),'В ГЛАВНОЕ МЕНЮ','menu')

    def world_view(self):
        self.canvas.fill((0,0,0,0),VIEW)
        pg.draw.rect(self.canvas,LINE,VIEW,1)
        if not self.state:
            return
        you=self.state['players'][self.state['you']]
        zone=self.state['zone']
        if not you['alive']:
            self.panel((VIEW.centerx-300,VIEW.y+16,600,36),BG,RED,7)
            self.text('ТЫ ВЫБЫЛ  ·  TAB — СМЕНИТЬ ИГРОКА',VIEW.centerx,VIEW.y+27,13,WHITE,True,'center')
        elif math.hypot(you['x']-zone['x'],you['y']-zone['y'])>zone['radius']:
            self.panel((VIEW.centerx-225,VIEW.y+16,450,36),(67,34,43),RED,7)
            self.text('ТЫ ВНЕ ЗОНЫ — ТЕРЯЕШЬ ЗДОРОВЬЕ',VIEW.centerx,VIEW.y+27,13,RED,True,'center')
        if self.aiming and VIEW.collidepoint(self.mouse) and you['duel'] is None and not self.paused:
            x,y=self.mouse
            armed=self.armed_card()
            color=CARDS[armed['kind']].color if armed else WHITE
            pg.draw.circle(self.canvas,color,(round(x),round(y)),10,1)
            for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
                pg.draw.line(self.canvas,color,(x+dx*14,y+dy*14),(x+dx*21,y+dy*21),2)
            self.text('ЛКМ — ВЫСТРЕЛ  /  ПКМ — ОТМЕНА',VIEW.centerx,VIEW.y+55,12,color,True,'center')
        self.panel((VIEW.x+12,VIEW.bottom-31,287,23),(15,23,29),None,5)
        self.text('ПКМ — КАМЕРА  /  КОЛЕСО — МАСШТАБ',VIEW.x+23,VIEW.bottom-25,10,WHITE)

    def shoot_at(self,point):
        if not self.aiming or not self.client or not self.state:
            return
        you=self.state['players'][self.state['you']]
        slot,identity=self.aiming
        if you['alive'] and you['duel'] is None and slot<len(you['hand']) and you['hand'][slot]['id']==identity:
            angle,pitch=self.controller.aim_angles()
            self.client.action('card',slot,angle=angle,pitch=pitch,expected=identity,target=self.controller.aim_point())
        self.aiming=None

    def freeworld_game(self):
        self.canvas.fill((0,0,0,0))
        state=self.state;you=state['players'][state['you']]
        online=state['online']
        self.panel((26,23,320,91 if online else 66),(13,24,36,185),None,10)
        self.text('GTA 6 ЗДОРОВОГО ЧЕЛОВЕКА',42,36,14,LIME,True)
        mode=f'ОНЛАЙН · {state["connected"]}/9 · {self.client.ping} мс' if online else 'ОДИНОЧНАЯ ПРОГУЛКА'
        self.text(f'{getattr(self,"fps",60):.0f} FPS  ·  {mode}',42,65,11,WHITE)
        if online:
            host=(self.addresses or ['127.0.0.1'])[0] if self.server else self.client.host
            self.text(f'Адрес комнаты  {host}:{self.client.port}',42,86,12,LIME,True)
        self.panel((595,23,250,42),(13,24,36,165),None,9)
        self.text('ПРИМОРСКИЙ РАЙОН',720,36,14,WHITE,True,'center')
        mini=pg.Rect(1194,24,220,166)
        self.panel(mini,(21,38,44,210),(109,143,149,160),9)
        scale=min((mini.w-12)/WORLD_W,(mini.h-12)/WORLD_H)
        ox,oy=mini.x+6,mini.y+6
        from .freeworld import ROAD_X,ROAD_Y
        for x in ROAD_X:pg.draw.line(self.canvas,(115,125,124),(ox+x*scale,oy),(ox+x*scale,oy+WORLD_H*scale),5)
        for y in ROAD_Y:pg.draw.line(self.canvas,(115,125,124),(ox,oy+y*scale),(ox+WORLD_W*scale,oy+y*scale),5)
        for b in state['buildings']:
            pg.draw.rect(self.canvas,(174,154,127),(ox+b['x']*scale,oy+b['y']*scale,b['w']*scale,b['h']*scale))
        for npc in state['npcs']:
            pg.draw.circle(self.canvas,(187,204,203),(round(ox+npc['x']*scale),round(oy+npc['y']*scale)),2)
        dealer=state['dealer']
        if dealer['near']:
            pg.draw.circle(self.canvas,(255,195,99),(round(ox+dealer['x']*scale),round(oy+dealer['y']*scale)),4)
        for animal in state.get('animals',[]):
            color={'dog':(242,193,107),'cat':(228,225,229),'bear':(193,139,94)}[animal['kind']]
            pg.draw.circle(self.canvas,color,(round(ox+animal['x']*scale),round(oy+animal['y']*scale)),3)
        for car in state.get('vehicles',[]):
            color=LIME if state.get('driving')==car['index'] else (126,196,245)
            pg.draw.rect(self.canvas,color,(ox+car['x']*scale-3,oy+car['y']*scale-3,6,6),border_radius=1)
        for player in state['players']:
            if player['alive'] and player['index']!=state['you']:
                pos=(round(ox+player['x']*scale),round(oy+player['y']*scale))
                pg.draw.circle(self.canvas,PLAYER_COLORS[player['index']],pos,4)
        pg.draw.circle(self.canvas,LIME,(round(ox+you['x']*scale),round(oy+you['y']*scale)),4)
        self.panel((26,728,310,108),(13,24,36,185),None,10)
        driving=next((c for c in state.get('vehicles',[]) if c['index']==state.get('driving')),None)
        mode=f'{abs(driving["speed"])*.036:.0f} КМ/Ч · ROADSTER' if driving else ('ОРУЖИЕ ПОЛУЧЕНО' if you['armed'] else 'БЕЗ ОРУЖИЯ')
        self.text(mode,42,743,15,WHITE,True)
        self.text('ЗДОРОВЬЕ',42,773,10,MUTED,True)
        pg.draw.rect(self.canvas,(52,69,70),(174,775,144,9),border_radius=3)
        pg.draw.rect(self.canvas,RED,(174,775,144*you['health']/100,9),border_radius=3)
        self.text('ВЫНОСЛИВОСТЬ',42,800,10,MUTED,True)
        pg.draw.rect(self.canvas,(52,69,70),(174,802,144,9),border_radius=3)
        pg.draw.rect(self.canvas,LIME,(174,802,144*you['stamina']/100,9),border_radius=3)
        nearby=[n for n in state['npcs'] if math.hypot(n['x']-you['x'],n['y']-you['y'])<220]
        cars=[c for c in state.get('vehicles',[]) if math.hypot(c['x']-you['x'],c['y']-you['y'])<390]
        hints=[]
        if dealer['near']:
            hints.append('E — сыграть в блэкджек с торговцем')
        elif driving or cars:
            hints.append(('E — выйти' if abs(driving['speed'])<180 else 'Пробел — тормоз, E — выход') if driving else 'E — угнать машину')
        elif nearby:
            npc=min(nearby,key=lambda n:math.hypot(n['x']-you['x'],n['y']-you['y']))
            hints.append(f'E — поговорить: {npc["name"]}')
        burning=next((c for c in state.get('vehicles',[]) if c['burn_remaining']>0),None)
        if burning:hints.append(f'Медведь в машине. Огонь: {math.ceil(burning["burn_remaining"])} с')
        elif state.get('bear_phase')=='respawning':hints.append(f'Медведь вернётся через {math.ceil(state["bear_respawn_remaining"])} с')
        self.notifications(state,hints)
        controls='W/S — ГАЗ / НАЗАД    A/D — РУЛЬ    SPACE — ТОРМОЗ    E — ВЫЙТИ    ALT + МЫШЬ — ОБЗОР' if driving else 'WASD — ИДТИ    SHIFT — БЕГ    SPACE — ПРЫЖОК    E — МАШИНА / РАЗГОВОР    ESC — МЕНЮ'
        self.panel((16,868,self.font(11).size(controls)[0]+22,26),(13,24,36,185),None,6)
        self.text(controls,26,875,11,WHITE)
        if state['blackjack']:
            self.blackjack_view(state['blackjack'])
        elif not you['alive']:
            self.text(f'ВОЗРОЖДЕНИЕ ЧЕРЕЗ {math.ceil(state["respawn"])} С',720,416,24,WHITE,True,'center')
        elif you['armed'] and not driving and not self.paused:
            color=RED if self.target_enemy is not None else WHITE
            for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
                pg.draw.line(self.canvas,color,(720+5*dx,450+5*dy),(720+13*dx,450+13*dy),2)
            self.panel((1081,868,349,26),(13,24,36,185),None,6)
            self.text('ЛКМ — ВЫСТРЕЛ / УДЕРЖИВАТЬ    ПКМ — ПРИЦЕЛ',1420,875,11,WHITE,align='right')
        if self.paused:
            self.buttons=[]
            self.modal('МЕНЮ ПРОГУЛКИ','ПРИМОРСКИЙ РАЙОН','Esc — вернуться к прогулке.')
            self.button((478,501,484,54),'ПРОДОЛЖИТЬ','pause',True)
            self.button((478,570,484,49),'В ГЛАВНОЕ МЕНЮ','menu')

    def blackjack_view(self,game):
        self.panel((390,155,660,565),(17,31,34,248),(119,154,119),18)
        self.text('БЛЭКДЖЕК',720,185,29,LIME,True,'center')
        self.text('Выиграй раздачу, чтобы получить оружие',720,227,15,WHITE,align='center')
        for y,label,cards,score in ((278,'ТОРГОВЕЦ',game['dealer'],game['dealer_score']),
                                    (402,'ТВОИ КАРТЫ',game['hand'],game['score'])):
            title=label if score is None else f'{label} · {score}'
            self.text(title,720,y,13,MUTED,True,'center')
            left=720-(len(cards)*46-6)/2
            for index,rank in enumerate(cards):
                x=left+index*46
                self.panel((x,y+27,40,58),WHITE if rank else (55,95,85),None,6)
                self.text(rank or '?',x+20,y+44,18,(23,46,43) if rank else WHITE,True,'center')
        result=game['result']
        if result:
            message={'win':'ПОБЕДА · ОРУЖИЕ ПОЛУЧЕНО','lose':'ТОРГОВЕЦ ВЫИГРАЛ','push':'НИЧЬЯ'}[result]
            self.text(message,720,532,20,LIME if result=='win' else WHITE,True,'center')
        else:
            self.button((452,532,252,54),'1 · ВЗЯТЬ КАРТУ','blackjack_hit',True)
            self.button((736,532,252,54),'2 · ХВАТИТ','blackjack_stand')
        self.button((560,613,320,50),'ESC · ВСТАТЬ ИЗ-ЗА СТОЛА','blackjack_close',size=13)

    def notifications(self,state,hints=()):
        now=time.monotonic();you=state['players'][state['you']]
        if state['elapsed']<getattr(self,'notice_elapsed',0):self.notices.clear();self.notice_seen.clear();self.last_notice=''
        self.notice_elapsed=state['elapsed']
        message=you.get('notice','')
        if message and message!=self.last_notice:self.notices.append((message,now+5))
        self.last_notice=message
        local=getattr(self,'local_notice',('',0))
        if local[1]>now and local!=getattr(self,'last_local',None):self.notices.append((local[0],now+4));self.last_local=local
        for message in reversed(state.get('feed',[])):
            if message not in self.notice_seen:self.notice_seen.add(message);self.notices.append((message,now+5))
        if len(self.notice_seen)>150:self.notice_seen=set(state.get('feed',[]))
        self.notices=deque(((text,end) for text,end in self.notices if end>now),maxlen=3)
        lines=[]
        for text in list(hints)+[text for text,_ in self.notices]:
            words=text.split();line='';count=0
            for word in words:
                if self.font(11).size((line+' '+word).strip())[0]>192:
                    lines.append(line);line=word;count+=1
                    if count>=2:line='…';break
                else:line=(line+' '+word).strip()
            if line:lines.append(line)
            lines.append('')
        if not you['alive'] and state['phase']=='playing' and state.get('mode')!='freeworld':lines.insert(0,'Ты выбыл. TAB — наблюдение.')
        if not lines:return
        lines=lines[:12]
        self.panel((1194,204,220,30+len(lines)*14),(13,24,36,215),(88,118,129,170),9)
        self.text('УВЕДОМЛЕНИЯ',1206,214,10,LIME,True)
        for i,line in enumerate(lines):self.text(line,1206,236+i*14,11,WHITE)

    def inventory_view(self,you):
        self.inventory_cards=[]
        self.inventory_panel=pg.Rect(240,160,940,570)
        self.box_area=pg.Rect(258,252,406,325);self.hand_area=pg.Rect(728,252,424,325);self.trash=pg.Rect(728,610,424,70)
        self.panel(self.inventory_panel,(13,24,36,243),(97,126,136),14)
        self.text('ИНВЕНТАРЬ · TAB / ESC — ЗАКРЫТЬ',710,181,21,LIME,True,'center')
        self.text('Двойной щелчок — переложить карту. Можно перетащить её мышью. В красную область — выбросить.',710,214,12,WHITE,align='center')
        chest=next((c for c in self.state.get('chests',[]) if c['id']==self.open_chest and 'cards' in c),None)
        title = 'ЯЩИК НЕ ОТКРЫТ · ПОДОЙДИ И НАЖМИ E'
        if chest:
            title = 'БОЛЬШОЙ СУНДУК' if chest.get('kind') == 'large' else 'ЯЩИК'
        self.text(title,266,240,11,LIME,True)
        self.text(f'ТВОЯ РУКА  {len(you["hand"])}/8',736,240,12,LIME,True)
        self.transfer_buttons = []
        if chest:
            for x, label, action, enabled in (
                (514, 'ВЗЯТЬ ВСЁ', 'take_all', chest['cards'] and len(you['hand']) < MAX_HAND),
                (995, 'СЛОЖИТЬ ВСЁ', 'store_all', you['hand'] and len(chest['cards']) < CHEST_CAPACITY),
            ):
                rect = pg.Rect(x, 232, 150, 28)
                color = LIME if enabled else MUTED
                self.panel(rect, (33, 48, 57), color, 5)
                self.text(label, rect.centerx, rect.y + 6, 12, color, True, 'center')
                if enabled:
                    self.transfer_buttons.append((rect, action, chest['id']))
        for source,cards,x in [('chest',chest['cards'] if chest else [],266),('hand',you['hand'],736)]:
            for i,instance in enumerate(cards):
                rect=pg.Rect(x+(i%4)*99,264+(i//4)*101,91,93)
                definition=CARDS[instance['kind']]
                self.panel(rect,(24,39,49),definition.color,7)
                self.text(str(instance['power']),rect.right-8,rect.y+7,16,definition.color,True,'right')
                self.icon(self.canvas,instance['kind'],(rect.centerx,rect.y+43),15,definition.color,2)
                self.text(definition.name,rect.centerx,rect.y+72,9,WHITE,True,'center')
                self.inventory_cards.append((rect,source,i,instance['id']))
                if rect.collidepoint(self.mouse):self.wrap(describe(instance),266,590,430,11,WHITE,16)
        self.panel(self.trash,(77,31,39),RED,8);self.text('ВЫБРОСИТЬ КАРТУ',self.trash.centerx,635,15,RED,True,'center')
        if self.drag:
            self.panel((self.mouse[0]-40,self.mouse[1]-25,80,50),(46,65,75,230),LIME,7)
            self.text('КАРТА',self.mouse[0],self.mouse[1]-6,11,WHITE,True,'center')

    def reset_inventory_input(self):
        self.drag = self.last_card_click = None
        self.transfer_buttons = []
        self.inventory_cards = []

    def inventory_down(self,point):
        if not self.controller.inventory or self.paused:return False
        for rect, action, chest_id in self.transfer_buttons:
            if rect.collidepoint(point) and chest_id == self.open_chest:
                self.client.action(action, container=chest_id)
                self.last_card_click = self.drag = None
                return True
        found=next(((source,slot,identity) for rect,source,slot,identity in self.inventory_cards if rect.collidepoint(point)),None)
        if found is None:
            self.last_card_click = None
        self.drag=found
        return True

    def inventory_up(self,point):
        if not self.drag:return
        source,slot,identity=self.drag;self.drag=None
        if not self.controller.inventory or not self.state or not self.client:return
        you=self.state['players'][self.state['you']]
        if not you['alive'] or you['duel'] is not None:return
        previous = self.last_card_click
        self.last_card_click = None
        clicked = any(rect.collidepoint(point) and card_id == identity and side == source
                      for rect, side, _, card_id in self.inventory_cards)
        if clicked and self.open_chest is not None:
            key = (self.open_chest, source, identity)
            now = time.monotonic()
            if previous and previous[0] == key and now - previous[1] <= 0.4:
                if source == 'chest':
                    self.client.action('take', self.open_chest, expected=identity)
                else:
                    self.client.action('store', slot, expected=identity, container=self.open_chest)
            else:
                self.last_card_click = (key, now)
            return
        if source=='chest' and self.hand_area.collidepoint(point):self.client.action('take',self.open_chest,expected=identity)
        elif source=='hand':
            if self.box_area.collidepoint(point) and self.open_chest is not None:self.client.action('store',slot,expected=identity,container=self.open_chest)
            elif self.trash.collidepoint(point) or not self.inventory_panel.collidepoint(point):self.client.action('drop',slot,expected=identity)

    def strike_map(self):
        self.map_rect=pg.Rect(360,195,720,540);rect=self.map_rect
        self.panel(rect,(17,33,40,245),(214,138,95),10)
        self.text('АВИАУДАР · КЛИК ПО КАРТЕ · ПКМ / 0 — ОТМЕНА',720,170,15,WHITE,True,'center')
        width,height=self.state.get('world_size',(WORLD_W,WORLD_H))
        for x,y,w,h in self.state['walls']:
            pg.draw.rect(self.canvas,(73,99,103),(rect.x+x/width*rect.w,rect.y+y/height*rect.h,max(1,w/width*rect.w),max(1,h/height*rect.h)))
        for p in self.state['players']:
            if p['alive']:pg.draw.circle(self.canvas,PLAYER_COLORS[p['index']],(round(rect.x+p['x']/width*rect.w),round(rect.y+p['y']/height*rect.h)),4)
        if rect.collidepoint(self.mouse):pg.draw.circle(self.canvas,RED,self.mouse,12,2)

    def strike_click(self,point):
        armed=self.armed_card()
        if not armed or armed['kind']!='airstrike':return False
        if hasattr(self,'map_rect') and self.map_rect.collidepoint(point):
            width,height=self.state.get('world_size',(WORLD_W,WORLD_H));r=self.map_rect
            target=[(point[0]-r.x)/r.w*width,(point[1]-r.y)/r.h*height]
            slot,identity=self.aiming;self.client.action('card',slot,expected=identity,angle=0,pitch=0,target=target);self.aiming=None
        return True

"""Card definitions plus persistent, server-rolled individual card values."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Card:
    kind: str
    name: str
    minimum: int
    maximum: int
    description: str
    color: tuple[int,int,int]
    category: str='duel'
    weight: int=10


CARDS={
    'attack':Card('attack','АТАКА',12,32,'Урон в дуэли. Сначала расходуется броня.',(255,126,115),weight=24),
    'heavy':Card('heavy','ТЯЖ. УДАР',26,48,'Мощный удар в дуэли.',(255,159,96),weight=8),
    'pierce':Card('pierce','ПРОБОЙ',10,24,'Урон в дуэли, игнорирует броню.',(245,183,110),weight=7),
    'vampire':Card('vampire','ВАМПИРИЗМ',14,30,'Урон в дуэли. Лечит на половину урона HP.',(216,143,233),weight=5),
    'shield':Card('shield','ЗАЩИТА',16,38,'Броня в дуэли. Предел — 70.',(110,198,255),weight=16),
    'barrier':Card('barrier','БАРЬЕР',32,58,'Сильная броня в дуэли. Предел — 70.',(104,225,227),weight=5),
    'heal':Card('heal','ЛЕЧЕНИЕ',16,34,'Восстанавливает HP, в том числе вне дуэли.',(182,235,132),'heal',16),
    'medkit':Card('medkit','АПТЕЧКА',30,54,'Восстанавливает HP. Максимум здоровья — 100.',(122,231,167),'heal',5),
    'adrenaline':Card('adrenaline','АДРЕНАЛИН',4,9,'Секунды ускорения +35%. Только вне дуэли.',(235,217,128),'survival',4),
    'rifle':Card('rifle','ВИНТОВКА',30,65,'Один патрон. Урон указан на карте. Дальность 50 м.',(184,181,255),'ranged',3),
    'grenade':Card('grenade','ГРАНАТА',24,55,'Один бросок. Максимальный урон на карте; радиус 2,2 м.',(241,144,160),'ranged',4),
}
CARDS.update({
    'trap':Card('trap','КАПКАН',6,10,'Через 1 с ловит наступившего соперника и обездвиживает на 2,5 с.',(202,163,111),'survival',4),
    'ball':Card('ball','ПОПРЫГУНЧИК СМЕРТИ',18,28,'Бросок с семью отскоками. Первое попадание наносит урон.',(232,115,187),'ranged',3),
    'opener':Card('opener','ПЕРВЫЙ УДАР',16,24,'На первом ходу дуэли наносит ещё 12 урона.',(243,189,86),weight=5),
    'parry':Card('parry','ПАРИРОВАНИЕ',1,1,'Следующую атаку блокирует полностью или наполовину (50/50). Отдельный шанс 50% вернуть половину исходного урона.',(128,209,221),weight=4),
    'hammer':Card('hammer','КУВАЛДА',12,20,'Урон в дуэли. Соперник пропускает следующий ход.',(227,177,125),weight=3),
    'airstrike':Card('airstrike','АВИАУДАР',34,46,'Выбери точку на карте. Через 1,2 с удар в радиусе 3,5 м.',(255,164,95),'ranged',2),
    'mine':Card('mine','МИНА',26,38,'Установка под собой. Взводится через секунду; живёт 60 с.',(219,178,102),'survival',5),
    'thorns':Card('thorns','ШИПАСТАЯ БРОНЯ',26,36,'Броня в дуэли; отражает 15 урона за удар до конца боя.',(147,191,210),weight=5),
    'cloak':Card('cloak','МАСКИРОВКА',4,6,'Секунды защиты от начала новой дуэли. Урон всё ещё проходит.',(181,189,204),'survival',4),
    'slime':Card('slime','СЛИЗЬ',8,14,'Бросок по дуге. При приземлении: проценты замедления в области 3 м на 8 секунд.',(152,214,118),'ranged',4),
    'automatic':Card('automatic','АВТОМАТ',8,12,'Одна очередь из 3 пуль. В дуэли — тройной урон карты.',(242,202,116),'ranged',4),
    'frag':Card('frag','ОСКОЛОЧНАЯ',26,36,'Взрыв через секунду и 8 осколков по 12 урона. В дуэли — двойной урон.',(232,141,123),'ranged',3),
    'flamer':Card('flamer','ОГНЕМЁТ',8,12,'8 струй на 8 м; горение 5 HP/с, 2,5 с. В дуэли +5 за следующие 3 своих хода.',(255,135,73),'ranged',3),
    'poison':Card('poison','ОТРАВЛЕНИЕ',24,34,'Урон сейчас и ещё 5 после следующих 3 своих ходов.',(172,211,95),weight=5),
    'antidote':Card('antidote','АНТИДОТ',8,14,'Броня, снимает яд и защищает от его повторного эффекта до конца дуэли.',(124,224,199),weight=4),
    'hook':Card('hook','КРЮК',4,8,'На 12 м: урон и притягивание к дуэли. В дуэли — тройной урон.',(153,204,219),'ranged',4),
    'radar':Card('radar','РАДАР',3,4,'Секунды подсветки игроков, карт и ящиков в радиусе 20 м.',(139,217,237),'survival',4),
    'energy':Card('energy','ЭНЕРГЕТИК',10,20,'Восстанавливает указанное число единиц выносливости.',(231,228,118),'survival',5),
    'turret':Card('turret','ТУРЕЛЬ',8,12,'Установка на 15 с. Пуля каждые 2 с, дальность 14 м. Не атакует дуэлянтов.',(181,180,219),'survival',2),
    'theft':Card('theft','ВОРОВСТВО',1,1,'Забирает случайную карту соперника. Только в дуэли.',(210,166,225),weight=4),
    'illusion':Card('illusion','ИЛЛЮЗИЯ',8,12,'Неподвижная приманка на указанное число секунд. Исчезает от одного попадания.',(182,161,237),'survival',3),
    'fridge':Card('fridge','ХОЛОДИЛЬНИК',5,9,'Бросок по дуге. При приземлении: проценты замедления в радиусе 3 м на 5 с; оставшихся врагов замораживает на 3 с.',(151,215,255),'ranged',3),
})

MAX_HAND=8
MAX_SHIELD=70
RANGED=frozenset(k for k,c in CARDS.items() if c.category=='ranged')


def roll_card(kind,rng,identity):
    definition=CARDS[kind]
    return dict(id=identity,kind=kind,power=rng.randint(definition.minimum,definition.maximum))


def describe(card):
    definition=CARDS[card['kind']]
    value=card['power']
    if card['kind']=='adrenaline':effect=f'{value} с ускорения'
    elif definition.category=='heal':effect=f'+{value} HP'
    elif card['kind'] in ('shield','barrier','thorns','antidote'):effect=f'+{value} брони'
    elif card['kind']=='grenade':effect=f'До {value} урона'
    elif card['kind'] in ('cloak','radar','illusion'):effect=f'{value} с'
    elif card['kind'] in ('slime','fridge'):effect=f'Замедление {value}%'
    elif card['kind']=='energy':effect=f'+{value} выносливости'
    elif card['kind']=='parry':effect='На одну атаку'
    elif card['kind']=='theft':effect='1 случайная карта'
    else:effect=f'{value} урона'
    return effect+'. '+definition.description


class Deck:
    """An inventory of instances: their IDs and values never change on transfer."""
    def __init__(self,cards=None):
        self.hand=[dict(card) for card in (cards or [])]
        self.discard=[]

    def add(self,card):
        if card['kind'] not in CARDS or len(self.hand)>=MAX_HAND:return False
        self.hand.append({key:card[key] for key in ('id','kind','power')})
        return True

    def use(self,slot):
        card=self.hand.pop(slot)
        self.discard.append(dict(card))
        return card

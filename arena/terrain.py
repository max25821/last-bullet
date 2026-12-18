"""Arena prototype traced in metres from the level plan (100 game units per metre)."""
import math

LAYOUT = 'bridge-streets'

# Ramp lips coincide with navigation cell centres on the two dry banks.
TUNNEL_X = 1440  # Centre of the turn under the bridge.
TUNNEL_HALF_WIDTH = 200
TUNNEL_NORTH, TUNNEL_SOUTH = 4200, 6600
RAMP_LENGTH = 520
TUNNEL_BOTTOM, TUNNEL_CEILING = -320, -45
PORTALS = ((1160, TUNNEL_NORTH), (2760, TUNNEL_SOUTH))
POCKET_MOUTH = TUNNEL_X + TUNNEL_HALF_WIDTH
POCKET_END = POCKET_MOUTH + 550
POCKET_NORTH, POCKET_SOUTH = 5100, 5450
POCKET_Y = (POCKET_NORTH + POCKET_SOUTH) / 2
PASSAGE = (PORTALS[0], (PORTALS[0][0],TUNNEL_NORTH+RAMP_LENGTH),
           (TUNNEL_X,POCKET_NORTH), (TUNNEL_X,POCKET_SOUTH),
           (PORTALS[1][0],TUNNEL_SOUTH-RAMP_LENGTH), PORTALS[1])
class Tunnel:
    def __init__(self, path, half_width, pocket=False):
        self.path = path
        self.portals = (path[0],path[-1])
        self.half_width = half_width
        self.pocket = pocket
        self.length = sum(math.dist(a,b) for a,b in zip(path,path[1:]))
        xs = [x for x,y in path]
        self.left = min(xs)-half_width
        self.right = max(max(xs)+half_width, POCKET_END if pocket else 0)
        self.north,self.south = path[0][1],path[-1][1]
        self.ramps = tuple((x-half_width,min(y,b),x+half_width,max(y,b))
                           for (x,y),(_,b) in zip(self.portals,(path[1],path[-2])))

    def covered(self,y):
        return self.path[1][1] <= y <= self.path[-2][1]

    def bed(self,y):
        fraction = min((y-self.north)/(self.path[1][1]-self.north),
                       (self.south-y)/(self.south-self.path[-2][1]))
        return TUNNEL_BOTTOM * max(0,min(1,fraction))

    def center_x(self,y):
        for (ax,ay),(bx,by) in zip(self.path,self.path[1:]):
            if y <= by:
                return ax + (bx-ax)*max(y-ay,0)/(by-ay)
        return self.portals[-1][0]

    def waypoint(self,pos,goal):
        points = self.path if pos[1] < goal[1] else reversed(self.path)
        for x,y in points:
            if min(pos[1],goal[1])+14 < y < max(pos[1],goal[1])-14:
                return x,y
        return goal


WEST_TUNNEL = Tunnel(PASSAGE,TUNNEL_HALF_WIDTH,pocket=True)
SERVICE_TUNNEL = Tunnel(((12520,2120),(12520,2480),(12280,3040),
                         (11240,3840),(11240,4200)),100)
TUNNELS = (WEST_TUNNEL,SERVICE_TUNNEL)
RAMP_OPENINGS = WEST_TUNNEL.ramps + SERVICE_TUNNEL.ramps
PORTAL_LINKS = {p:(t.portals[1-i],t) for t in TUNNELS for i,p in enumerate(t.portals)}


def tunnel_at(x,y):
    for t in TUNNELS:
        if t.left <= x <= t.right and t.north <= y <= t.south:
            return t


def below_ceiling(x,y):
    tunnel = tunnel_at(x,y)
    return tunnel is not None and tunnel.covered(y)


def on_open_ramp(x,y):
    return any(l <= x <= r and a <= y <= b for l,a,r,b in RAMP_OPENINGS)


def ground_height(x, y, z, radius=0):
    tunnel = tunnel_at(x,y)
    if tunnel is None:
        return 0
    if (z <= TUNNEL_CEILING and POCKET_NORTH+radius <= y <= POCKET_SOUTH-radius
            and TUNNEL_X <= x <= POCKET_END-radius):
        return TUNNEL_BOTTOM
    if abs(x-tunnel.center_x(y)) + radius > tunnel.half_width:
        return 0
    if tunnel.covered(y) and z > TUNNEL_CEILING:
        return 0
    return tunnel.bed(y)


def underground_solid(x, y, z, radius=0):
    if z >= 0:
        return False
    return (z < ground_height(x, y, z, radius)
            or (below_ceiling(x,y) and z >= TUNNEL_CEILING))


def section_strip(sections):
    pairs = [((a*100,b*100),(c*100,d*100)) for a,b,c,d in sections]
    return tuple((left,right,next_right,next_left)
                 for (left,right),(next_left,next_right) in zip(pairs,pairs[1:]))


RIVER_TILES = section_strip([
    (30,0,40,0),(30,10,40,15),(20,24,30,26),(15,40,22,40),
    (14,63,20,60),(17,81,25,78),(14,98,21,101),(0,105,6,108),(0,108,6,108),
]) + section_strip([
    (97,0,104.5,0),(98,15,108,13),(110,34,120,26),(137,52,150,44),
    (164,54,164,44),
])

# Deck rectangles extend onto both banks. Long axis follows the crossing.
BRIDGES = ((1550,3130,1260,310),(1330,5100,800,320),(1420,7350,1190,340),
           (10850,1330,340,2220),(12800,3150,350,1810))

# Each run ends at the edge of a bridge deck or meets another street.
STREETS = (
    ((2200,1000),(810,1000),(810,7520),(1420,7520)),
    ((1550,3285),(810,3285)), ((1330,5260),(810,5260)),
    ((2810,3285),(6400,3285),(6400,3900),(9200,3900)),
    ((2130,5260),(6400,5260)), ((2610,7520),(6400,7520)),
    ((3600,3285),(3600,9420),(8200,9420)),
    ((6400,3900),(6400,6280),(9200,6280),(9200,3900)),
    ((6400,6280),(6400,7520)), ((8200,9420),(8200,6280)),
    ((5000,3285),(5000,1260),(8900,1260),(8900,3900)),
    ((9200,3900),(11020,3900),(11020,3550)),
    ((11020,1330),(11020,1040),(14000,1040)),
    ((12355,1040),(12355,1980)),
    ((12975,3150),(13600,3150),(13600,1580),(12355,1580)),
    ((12975,4960),(12975,5920)), ((9200,5920),(14600,5920),(14600,9420),(8200,9420)),
    ((11800,5920),(11800,8600),(14600,8600)),
)
ROAD_WIDTH = 210


def street_rect(a,b):
    x,y = a
    u,v = b
    if y == v:
        return min(x,u),y-ROAD_WIDTH//2,abs(x-u),ROAD_WIDTH
    return x-ROAD_WIDTH//2,min(y,v),ROAD_WIDTH,abs(y-v)


ROADS = tuple(street_rect(a,b) for run in STREETS for a,b in zip(run,run[1:]))
STARTS = ((2200,1000),(8200,1000),(14200,1000),(1050,5550),(8800,5800),(14400,6100),
          (3380,9300),(8200,9800),(14200,9800),(4600,2700),(11800,2300),
          (4600,8100),(11800,8100))


def house_lots(rng):
    """Draw building footprints in rows facing the public streets."""
    for x,y,w,h in ROADS:
        horizontal = w > h
        length = max(w,h)
        for side in (-1,1):
            for offset in range(300,length-250,680):
                front,depth = rng.choice(((360,295),(425,320),(315,360),(485,285)))
                along = offset + rng.randint(-55,55)
                across = ROAD_WIDTH/2 + rng.randint(55,150) + depth/2
                if horizontal:
                    yield int(x+along-front/2),int(y+h/2+side*across-depth/2),front,depth
                else:
                    yield int(x+w/2+side*across-depth/2),int(y+along-front/2),depth,front

# Pump hall on the far bank. Rectangles are x, y, width, depth in centimetres.
STATION_ROOF = (12120,1980,760,620)
STATION_CEILING = 340
STATION_SILL = (12450,2560,240,40)
STATION_PUMP = (12655,2090,145,170)
STATION_COVER = ((11470,1770,250,65),(11790,1870,230,65))
STATION_CHEST = (12710,2420)
STATION_WALLS = {
    (12120,1980,40,620):340, (12840,1980,40,620):340,
    (12160,1980,85,40):340, (12465,1980,375,40):340,
    (12160,2560,290,40):340, (12690,2560,150,40):340,
    STATION_SILL:88, STATION_PUMP:145, STATION_ROOF:374,
    **dict.fromkeys(STATION_COVER,195),
}


def at_station(x,y,margin=0):
    sx,sy,width,depth = STATION_ROOF
    return sx-margin <= x <= sx+width+margin and sy-margin <= y <= sy+depth+margin

# Each route ends on the walkable roof of its landmark.
WEST = ((320,2270,220,210),(295,2560,270,240),(240,2890,350,240),(140,3180,550,600))
SOUTHEAST = ((13380,8280,220,200),(13090,8230,220,230),
             (12770,8180,240,240),(12670,7490,640,630))
CATHEDRAL = ((7720,5550,270,240),(7380,5400,250,240),(7110,4890,340,430),
             (7300,4440,310,350),(7690,4120,370,270),(7780,4490,440,990))
COURSES = (WEST,SOUTHEAST,CATHEDRAL)
ROOFS = tuple(route[-1] for route in COURSES)
# Side chapels form the rounded outline and share the central roof elevation.
CHAPELS = ((7590,4580,190,810),(8220,4580,190,810),
           (7500,4770,90,430),(8410,4770,90,430))
BELL_TOWER = (8500,4810,220,260)


def bounds(poly):
    xs,ys = zip(*poly)
    return min(xs),min(ys),max(xs),max(ys)


RIVER_BOUNDS = tuple(bounds(poly) for poly in RIVER_TILES)


def in_water(x,y):
    if any(bx <= x <= bx+w and by <= y <= by+h for bx,by,w,h in BRIDGES):
        return False
    for (left,top,right,bottom),poly in zip(RIVER_BOUNDS,RIVER_TILES):
        if not (left <= x <= right and top <= y <= bottom):
            continue
        inside = False
        for (ax,ay),(bx,by) in zip(poly,poly[1:]+poly[:1]):
            if (ay>y) != (by>y) and x < ax+(y-ay)*(bx-ax)/(by-ay):
                inside = not inside
        if inside:
            return True
    return False


def center(rect):
    x,y,w,h = rect
    return x+w/2,y+h/2


def entrance(course):
    a,b = map(center,course[:2])
    dx,dy = a[0]-b[0],a[1]-b[1]
    length = math.hypot(dx,dy)
    reach = min(course[0][2]/(2*abs(dx)) if dx else math.inf,
                course[0][3]/(2*abs(dy)) if dy else math.inf) + 85/length
    return a[0]+dx*reach,a[1]+dy*reach

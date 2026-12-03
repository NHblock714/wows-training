"""Per-scenario geometry for four berths on each side of an objective."""
from copy import deepcopy
from functools import lru_cache
from itertools import combinations
import json
from math import hypot
from pathlib import Path


@lru_cache(maxsize=1)
def _registry():
    return json.loads(Path(__file__).with_name('duel_sector_layouts.json').read_bytes())['layouts']


def design_layout(layout, water=None):
    width, height = layout['width_km'], layout['height_km']
    points = layout['points']
    centers = {p['name']: (p['u']*width, p['v']*height) for p in points}
    def distance(a, b):
        return hypot(a[0]-b[0], a[1]-b[1])
    pairs = list(combinations(centers, 2))
    neighbors = {name: [] for name in centers}
    for a,b in pairs:
        ab = distance(centers[a],centers[b])
        if not any(distance(centers[a],c)**2 + distance(centers[b],c)**2 < ab**2 - 1e-6
                   for k,c in centers.items() if k not in (a,b)):
            neighbors[a].append(b)
            neighbors[b].append(a)
    # Align local formations with the main axis of this particular layout.
    if pairs:
        a,b=max(pairs,key=lambda pair: distance(centers[pair[0]],centers[pair[1]]))
        dx,dy=centers[b][0]-centers[a][0],centers[b][1]-centers[a][1]
    else:
        dx,dy=1,0
    span=hypot(dx,dy) or 1
    dx,dy=dx/span,dy/span
    if dx<0 or dx==0 and dy<0:
        dx,dy=-dx,-dy
    def normalized(x,y,berth=False):
        u,v=max(.015,min(.985,x/width)),max(.015,min(.985,y/height))
        if berth and water:
            u,v=water(u,v)
        return [round(u,6),round(v,6)]
    # A forward reserve anchorage chosen from the layout, separate from the point centers.
    mean=(sum(x for x,y in centers.values())/len(points),sum(y for x,y in centers.values())/len(points))
    candidates=[(width*u,height*v) for u in (.32,.41,.5,.59,.68) for v in (.32,.41,.5,.59,.68)]
    home=max(candidates,key=lambda c:min(8,min(distance(c,p) for p in centers.values()))-.5*distance(c,mean))
    home_links=sorted(centers,key=lambda k:distance(home,centers[k]))[:2]
    zones=[]
    for name in ('home',*centers):
        p=next((p for p in points if p['name']==name),None)
        x,y=centers.get(name,home)
        radius=min(p['radius_u']*width,p['radius_v']*height) if p else 7.
        lateral=min(radius*.48,3.8) if p else 4.
        fore=min(radius*.47,2.8) if p else 3.5
        positions=[]; origins=[]
        for side in (0,1):
            sign=1 if side==0 else -1
            across=x-sign*dy*fore,y+sign*dx*fore
            origins.append(normalized(*across))
            positions.append([normalized(across[0]+dx*(lane-1.5)*lateral,
                                         across[1]+dy*(lane-1.5)*lateral,True) for lane in range(4)])
        links=home_links if name=='home' else neighbors[name]+(['home'] if name in home_links else [])
        zone=dict(id=name,label='本阵' if name=='home' else name+' 点',neighbors=links,
                  center=normalized(x,y),origins=origins,positions=positions)
        if p:
            for key in ('radius_u','radius_v','points_per_tick','interval_seconds','weight_by_class'):
                zone[key]=p[key]
        zones.append(zone)
    return dict(layout_id=layout['layout_id'],map_id=layout['map_id'],home_id='home',
                width_km=width,height_km=height,zones=zones)


class SectorLayout:
    def __init__(self,layout):
        self.rule=_registry().get(layout['layout_id'])
        if self.rule is None:
            self.rule=design_layout(layout)
        self._by_name={z['id']:z for z in self.rule['zones']}
        self.zones=tuple(self._by_name)

    def slot_position(self,side,sector,lane):
        return tuple(self._by_name[sector]['positions'][side][lane])

    def center(self,side,sector):
        zone=self._by_name[sector]
        return tuple(zone['origins'][side] if sector=='home' else zone['center'])

    def distance_km(self,a,b):
        return hypot((a[0]-b[0])*self.rule['width_km'],(a[1]-b[1])*self.rule['height_km'])

    def nearest_lane(self, side, sector, position):
        berths = self._by_name[sector]['positions'][side]
        return min(range(len(berths)), key=lambda lane: self.distance_km(position, berths[lane]))

    def neighbors(self, sector):
        return self._by_name[sector]['neighbors']

    def adjacent(self,a,b):
        return a==b or b in self._by_name[a]['neighbors']

    def view(self):
        return deepcopy(self.rule)

    def apply_objectives(self,points,turn_seconds):
        """Use the selected scenario's rules for scoring as well as for display."""
        for point in points:
            zone=self._by_name[point['name']]
            point['u'],point['v']=zone['center']
            for key in ('radius_u','radius_v','points_per_tick','interval_seconds','weight_by_class'):
                point[key]=deepcopy(zone[key])
            point['yield_points']=(turn_seconds//point['interval_seconds'])*point['points_per_tick']

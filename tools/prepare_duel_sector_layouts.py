"""Generate a separate playable chart for every registered conquest scenario."""
from argparse import ArgumentParser
from functools import lru_cache
from io import BytesIO
from math import hypot
from pathlib import Path
import json
import sys

from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from wows_training.duel_conquest import conquest_pool
from wows_training.duel_sector_layout import design_layout
from wows_training.tactical_map_catalog import read_map_art


def water_locator(map_id):
    _,land=read_map_art(map_id)
    with Image.open(BytesIO(land)) as im:
        alpha=im.convert('RGBA').getchannel('A')
    w,h=alpha.size
    @lru_cache(maxsize=None)
    def nearest(u,v):
        x,y=round(u*(w-1)),round(v*(h-1))
        for radius in range(0,max(w,h)+1,2):
            offsets={(i,edge) for edge in (-radius,radius) for i in range(-radius,radius+1,2)}
            offsets.update((b,a) for a,b in tuple(offsets))
            for dx,dy in sorted(offsets,key=lambda d:(hypot(*d),d)):
                a,b=x+dx,y+dy
                if 1<=a<w-1 and 1<=b<h-1 and alpha.getpixel((a,b))<64:
                    return a/(w-1),b/(h-1)
        raise ValueError(f'No navigable cell in {map_id}')
    return nearest


def build():
    layouts={}
    for name,rows in sorted(conquest_pool().items()):
        water=water_locator(name)
        for row in rows:
            layouts[row['layout_id']]=design_layout(row,water)
    return layouts


def table(layouts):
    rows=['# 舰历对决地图与战区规则','',
          '每行对应一个可实际抽取的地图与场景组合。点宽为原图占领区横向直径；相邻点满足跨区交战的几何条件，最终仍要核对武器射程。本阵支援单独按公里数判断。','',
          '| 地图 | 场景 | 点宽（km） | 每跳分值 / 间隔 | 相邻战区（不含本阵） |',
          '| --- | --- | --- | --- | --- |']
    for map_rows in conquest_pool().values():
        for rec in map_rows:
            rule=layouts[rec['layout_id']]
            sites=[s for s in rule['zones'] if s['id']!='home']
            widths='、'.join(f"{s['id']} {2*s['radius_u']*rule['width_km']:.1f}" for s in sites)
            ticks='、'.join(f"{s['id']} {s['points_per_tick']} 分 / {s['interval_seconds']} 秒" for s in sites)
            links='、'.join(f"{s['id']}–{n}" for s in sites for n in s['neighbors'] if n!='home' and s['id']<n)
            rows.append(f"| {rec['map_name']} | `{rec['layout_id'].rsplit('/',1)[1]}` | {widths} | {ticks} | {links} |")
    return '\n'.join(rows)+'\n'


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    path=ROOT/'src/wows_training/duel_sector_layouts.json'
    layouts=build()
    entries=[json.dumps(k)+': '+json.dumps(v,ensure_ascii=False,separators=(',',':')) for k,v in sorted(layouts.items())]
    data='{"layouts": {\n  '+',\n  '.join(entries)+'\n}}\n'
    for dest,text in ((path,data),(ROOT/'docs/舰历对决地图与战区规则.md',table(layouts))):
        if args.check:
            if dest.read_text('utf8')!=text:
                raise SystemExit(f'{dest.name} needs regeneration')
        else:
            dest.write_text(text,'utf8')
    print(f'{len(layouts)} sector layouts')

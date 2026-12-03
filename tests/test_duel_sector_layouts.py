import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from wows_training.duel_conquest import conquest_pool
from wows_training.duel_engine import DuelGame
from wows_training.duel_sector_layout import SectorLayout, _registry
from wows_training.tactical_map_catalog import read_map_art


class ScenarioGeometryTests(unittest.TestCase):
    def test_every_playable_layout_has_its_own_scores_water_berths_and_connected_graph(self):
        pool=conquest_pool()
        self.assertEqual(set(_registry()), {r['layout_id'] for rows in pool.values() for r in rows})
        for map_id,rows in pool.items():
            with Image.open(BytesIO(read_map_art(map_id)[1])) as im:
                land=im.convert('RGBA').getchannel('A')
            for row in rows:
                with self.subTest(scenario=row['layout_id']):
                    chart=SectorLayout(row)
                    zones={z['id']:z for z in chart.view()['zones']}
                    reached={'home'}
                    for _ in zones:
                        reached.update(n for z in tuple(reached) for n in zones[z]['neighbors'])
                    self.assertEqual(reached,set(chart.zones))
                    for point in row['points']:
                        z=zones[point['name']]
                        self.assertEqual(z['center'],[round(point[k],6) for k in ('u','v')])
                        for k in ('points_per_tick','interval_seconds','weight_by_class'):
                            self.assertEqual(z[k],point[k])
                    for name,z in zones.items():
                        for n in z['neighbors']:
                            self.assertTrue(chart.adjacent(n,name))
                        for side in (0,1):
                            slots=[chart.slot_position(side,name,i) for i in range(4)]
                            self.assertEqual(len(set(slots)),4)
                            for u,v in slots:
                                self.assertLess(land.getpixel((round(u*(land.width-1)), round(v*(land.height-1)))),64)
                                if name!='home':
                                    self.assertLessEqual(((u-z['center'][0])/z['radius_u'])**2+
                                                         ((v-z['center'][1])/z['radius_v'])**2,1.01)

    def test_north_competitive_and_random_use_different_links_and_income(self):
        maps={r['layout_id'].rsplit('/',1)[1]:r for r in conquest_pool()['15_NE_north']}
        random,clan=(SectorLayout(maps[k]) for k in ('domination_3point','cvc_domination'))
        self.assertFalse(random.adjacent('A','C'))
        self.assertTrue(clan.adjacent('A','C'))
        self.assertEqual([c.view()['zones'][1]['interval_seconds'] for c in (random,clan)],[5,4])
        # Play one whole 20-second action with the same point held on either layout.
        for scenario,gain in [('domination_3point',12),('cvc_domination',15)]:
            with patch('wows_training.duel_conquest.conquest_pool',return_value={'15_NE_north':[maps[scenario]]}):
                game=DuelGame(seed=1,first=0,battle_mode='conquest',sector_battle=True)
            for seat in (0,1):
                game.apply(seat,dict(type='mulligan',cards=[]))
            game.conquest.sites['A']['owner']=0
            before=game.conquest.score[0]
            game.apply(0,dict(type='end'))
            self.assertEqual(game.view(0)['conquest']['score'][0]-before,gain)

    def test_stationary_bows_face_each_other_in_each_layout(self):
        game=DuelGame(seed=1,first=0,battle_mode='conquest',sector_battle=True)
        op=game.conquest
        for rows in conquest_pool().values():
            for row in rows:
                op.layout=row
                op.sectors=SectorLayout(row)
                for zone in op.sectors.zones:
                    for lane in range(4):
                        card=SimpleNamespace(uid='sample',sector=zone,lane=lane)
                        a,b=(op.heading_deg(side,card) for side in (0,1))
                        self.assertAlmostEqual((b-a)%360,180,places=4)

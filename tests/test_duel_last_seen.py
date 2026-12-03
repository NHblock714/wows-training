from copy import deepcopy
from dataclasses import replace
import unittest
from math import atan2, degrees

from test_duel_conquest import chart
from test_duel_equipment import battlefield


def setup():
    game, blue, red = battlefield(('dusk',), ('reef', 'tide'))
    game.battle_mode = 'conquest'
    game.conquest = chart()
    return game, blue['dusk'], red['reef'], red['tide']


def contacts(game, seat, side):
    return [m for m in game.view(seat)['conquest']['contacts'] if m['side'] == side]


def send_cruiser_out(game, cruiser, point):
    game.apply(0, dict(type='end'))
    game.apply(1, dict(type='end', contest=cruiser.uid, point=point))


class LastSeenTests(unittest.TestCase):
    def test_reported_sailing_heading_uses_observed_displacement_and_stays_with_ghost(self):
        game,scout,cruiser,_=setup()
        op=game.conquest
        origin=op._position(1,cruiser.uid)
        opposite=deepcopy(game)
        for table,site in ((game,'C'),(opposite,'A')):
            send_cruiser_out(table,cruiser,site)
        self.assertEqual(contacts(game,0,1),contacts(opposite,0,1))
        self.assertEqual(contacts(game,0,1)[0]['heading_deg'],180.)
        pos=op._position(1,cruiser.uid)
        bearing=degrees(atan2((pos[0]-origin[0])*op.layout['width_km'],
                              -(pos[1]-origin[1])*op.layout['height_km']))%360
        own=next(c for c in contacts(game,1,1) if c['label']==cruiser.spec.name)
        self.assertAlmostEqual(own['heading_deg'],bearing,places=2)

    def test_home_last_known_alternate_orders_and_natural_reacquisition(self):
        game, scout, cruiser, hidden = setup()
        self.assertEqual(contacts(game, 0, 1), [dict(side=1, label=cruiser.spec.name, ship_class='CA',
                                                   u=.5, v=.16, heading_deg=180., status='spotted', last_seen_elapsed_s=0)])
        self.assertEqual(contacts(game, 1, 0), [])
        self.assertEqual([m['label'] for m in contacts(game, None, 1)], [cruiser.spec.name])
        other = deepcopy(game)
        # No client needs to be watching while moves are made. Public sightings are authoritative.
        send_cruiser_out(game, cruiser, 'C')
        send_cruiser_out(other, cruiser, 'A')
        known = contacts(game, 0, 1)
        self.assertEqual(known, [dict(side=1, label=cruiser.spec.name, ship_class='CA', u=.5, v=.16,
                                     status='last_seen', heading_deg=180., last_seen_elapsed_s=20)])
        self.assertEqual(known, contacts(other, 0, 1))
        self.assertEqual(known, contacts(game, None, 1))
        self.assertEqual(known, contacts(deepcopy(game), 0, 1))
        own = contacts(game, 1, 1)
        self.assertEqual({m['label'] for m in own}, {cruiser.spec.name, hidden.spec.name})
        self.assertTrue(all(m['status'] == 'friendly' for m in own))
        self.assertNotEqual(own, contacts(other, 1, 1))
        self.assertNotIn(cruiser.uid, str(game.view(0)['conquest']))
        self.assertNotIn(hidden.spec.name, str(known))
        game.apply(0, dict(type='end', contest=scout.uid, point='C'))
        self.assertEqual(contacts(game, 0, 1), known)
        game.apply(1, dict(type='end'))
        seen = contacts(game, 0, 1)
        self.assertEqual([(m['label'],m['status']) for m in seen], [(cruiser.spec.name,'spotted')])
        self.assertEqual(seen[0]['last_seen_elapsed_s'], 80)
        self.assertNotEqual((seen[0]['u'],seen[0]['v']), (.5,.16))
        self.assertEqual(seen, contacts(game, None, 1))
        self.assertNotIn('point', seen[0])

    def test_only_publicly_identified_sinking_erases_enemy_and_spectator_memory(self):
        for concealed in (True, False):
            with self.subTest(concealed=concealed):
                game, _, cruiser, _ = setup()
                if concealed:
                    send_cruiser_out(game, cruiser, 'C')
                else:
                    game.apply(0, dict(type='end'))
                before = contacts(game, 0, 1)
                game._hit(0,1,cruiser,cruiser.hp,source='fixture')
                game._sweep()
                for seat in (0, None):
                    self.assertEqual(contacts(game,seat,1), before if concealed else [])
                    self.assertEqual(any(e['type']=='sink' and e.get('card')==cruiser.uid
                                         for e in game.view(seat)['events']), not concealed)
                self.assertNotIn(cruiser.spec.name, [m['label'] for m in contacts(game,1,1)])

    def test_new_series_round_starts_with_empty_sightings(self):
        game, _, cruiser, _ = setup()
        game.config = replace(game.config, best_of=3)
        send_cruiser_out(game, cruiser, 'C')
        self.assertEqual(contacts(game,None,1)[0]['status'],'last_seen')
        game.conquest.score[0] = game.conquest.score_target
        game.apply(0, dict(type='end'))
        self.assertEqual(game.phase, 'finished')
        for seat in (0, 1):
            game.apply(seat, dict(type='series_ready',round=1))
        self.assertEqual((game.series_round, game.phase), (2,'mulligan'))
        for seat in (0, 1, None):
            self.assertEqual(game.view(seat)['conquest']['contacts'], [])

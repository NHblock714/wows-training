"""Exercise time pools and fleet withdrawal through real action commands."""
from dataclasses import replace
import unittest

from test_duel_equipment import ability, attack, battlefield, next_side
from wows_training.duel_engine import catalog


class DuelTimedGearTests(unittest.TestCase):
    def test_native_time_pools_are_mapped_as_switches(self):
        pools = {ship['name']: {a['key']: a['duration_max'] for a in ship['abilities'] if a.get('timed')}
                 for ship in catalog() if any(a.get('timed') for a in ship['abilities'])}
        self.assertEqual(pools, {
            '西伯利亚': {'timed_heal': 100}, '托尔': {'timed_boost': 135}, '瓦娜迪斯': {'timed_boost': 180},
            '布洛士': {'timed_smoke': 200}, '拉菲': {'timed_smoke': 80}, '絮库夫': {'timed_spotter': 240},
            '七月二十日': {'timed_gun_reload': 80},
        })

    def test_new_switch_must_run_once_and_may_stop_next_preparation(self):
        laffey_key, thor_key = 'ship_3550361584', 'ship_4284429616'
        game, blue, _ = battlefield((laffey_key, thor_key), ())
        laffey = blue[laffey_key]
        gear = laffey.equipment
        toggle = dict(type='ability', card=laffey.uid, ability='timed_smoke')
        def updates():
            return [e['timed_phase'] for e in game.view(0)['events']
                    if e.get('key') == 'timed_smoke' and 'timed_phase' in e]
        ability(game, laffey, 'timed_smoke')
        initial = game.view(0)
        self.assertTrue(initial['preparation_open'])
        self.assertNotIn(toggle, initial['legal'])
        self.assertEqual(updates(), ['enabled'])
        self.assertEqual(gear.timed_remaining['timed_smoke'], 80)
        self.assertEqual(gear.smoke, '')
        with self.assertRaises(ValueError):
            game.apply(0, toggle)
        self.assertEqual(game.view(0), initial)
        ability(game, blue[thor_key], 'timed_boost')
        next_side(game)
        self.assertEqual((gear.timed_remaining['timed_smoke'], gear.personal_smoke, gear.hidden),
                         (60, 'short_smoke', True))
        self.assertEqual(updates(), ['enabled','applied'])
        next_side(game)
        self.assertEqual(gear.smoke, '')
        self.assertIn(toggle, game.legal_actions(0))
        game.apply(0, toggle)
        self.assertFalse(gear.timed_enabled)
        next_side(game)
        self.assertEqual((gear.timed_remaining['timed_smoke'], gear.smoke), (60, ''))
        self.assertEqual(updates(), ['enabled','applied','disabled'])
        next_side(game)
        game.apply(0, toggle)
        for remaining in (40, 20, 0):
            next_side(game)
            self.assertEqual(gear.timed_remaining['timed_smoke'], remaining)
            next_side(game)
        self.assertFalse(gear.timed_enabled)
        self.assertNotIn(toggle, game.legal_actions(0))
        self.assertEqual(updates(), ['enabled','applied','disabled','enabled','applied','applied','applied'])

    def test_each_last_partial_pool_emits_one_full_effect_only_for_its_audience(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        for ship_id, key in (('3550426576', 'timed_heal'), ('4284429616', 'timed_boost'),
                             ('3550361584', 'timed_smoke'), ('3549869904', 'timed_spotter'),
                             ('4284364112', 'timed_gun_reload')):
            with self.subTest(key=key):
                hull = 'ship_' + ship_id
                table = sector_game((hull, *[k for k in TRAINING_SHIPS if k != hull][:9]))
                ship = berth(table, 0, hull, 'home', 0)
                ship.equipment.timed_remaining[key] = 15
                ability(table, ship, key)
                next_side(table)
                applied = [e for e in table.view(0)['events'] if e.get('timed_phase') == 'applied']
                self.assertEqual([(e['card'], e['key'], e['duration_spent'], e['duration_effect'],
                                   e['duration_remaining']) for e in applied], [(ship.uid, key, 15, 20, 0)])
                for viewer in (1, None):
                    self.assertFalse(any(e.get('key') == key for e in table.view(viewer)['events']))
                next_side(table)
                self.assertNotIn(dict(type='ability', card=ship.uid, ability=key), table.legal_actions(0))
                next_side(table)
                self.assertEqual(ship.equipment.timed_remaining[key], 0)
                self.assertEqual(sum(e.get('timed_phase') == 'applied' for e in table.view(0)['events']), 1)

    def test_visible_frontline_effect_reaches_both_seats_without_spending_twice(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        hull = 'ship_4284429616'
        table = sector_game((hull, *[k for k in TRAINING_SHIPS if k != hull][:9]))
        thor = berth(table, 0, hull, 'A', 0)
        thor.equipment.directly_detected = True
        ability(table, thor, 'timed_boost')
        table.apply(0, dict(type='reposition', card=thor.uid, lane=1))
        next_side(table)
        for viewer in (0, 1, None):
            applied = [e for e in table.view(viewer)['events'] if e.get('timed_phase') == 'applied']
            self.assertEqual([(e['card'], e['key'], e['duration_remaining']) for e in applied],
                             [(thor.uid, 'timed_boost', 115)])

    def test_withdrawal_uses_speed_and_armed_boost(self):
        game, blue, _ = battlefield(('wake', 'foam', 'solstice', 'ship_4284429616'), ())
        thor = blue['ship_4284429616']
        def costs():
            return {card['key']: card['withdraw_cost'] for card in game.view(0)['players'][0]['board']}
        self.assertEqual(costs(), {'wake': 0, 'foam': 1, 'solstice': 2, 'ship_4284429616': 1})
        ability(game, thor, 'timed_boost')
        self.assertEqual(costs()['ship_4284429616'], 0)
        self.assertNotIn({'type': 'end', 'guard': thor.uid}, game.legal_actions(0))
        before = game._players[0].energy
        game.apply(0, {'type': 'withdraw', 'card': thor.uid})
        self.assertEqual(game._players[0].energy, before)
        self.assertEqual(thor.equipment.timed_remaining['timed_boost'], 115)
        self.assertTrue(thor.off_board)

    def test_repair_uses_time_paid_and_native_rate_at_end(self):
        game, blue, _ = battlefield(('ship_3550426576',), ())
        sibir = blue['ship_3550426576']
        sibir.spec = replace(sibir.spec, hp=10)
        sibir.hp = 10
        game._hit(1, 0, sibir, 5, source='example', impact='fire')
        self.assertEqual(sibir.view()['recovery']['next_full_use'], 1)
        ability(game, sibir, 'timed_heal')
        self.assertEqual(sibir.hp, 5)
        next_side(game)
        self.assertEqual((sibir.hp, sibir.equipment.timed_remaining['timed_heal']), (6, 80))
        self.assertEqual(sibir.view()['recovery']['next_full_use'], 1)
        next_side(game)
        next_side(game)
        self.assertEqual((sibir.hp, sibir.equipment.timed_remaining['timed_heal']), (7, 60))

    def test_observer_extends_range_and_reload_booster_readies_only_once(self):
        game, blue, red = battlefield(('ship_3549869904',), ('dawn',))
        scout, target = blue['ship_3549869904'], red['dawn']
        target.lane = 2
        def can_engage():
            return any(action['type'] == 'attack' and action['target'] == target.uid for action in game.legal_actions(0))
        self.assertFalse(can_engage())
        ability(game, scout, 'timed_spotter')
        self.assertTrue(can_engage())
        attack(game, scout, target)
        self.assertEqual(scout.equipment.timed_remaining['timed_spotter'], 220)

        game, blue, _ = battlefield(('ship_4284364112',), ())
        julio = blue['ship_4284364112']
        ability(game, julio, 'timed_gun_reload')
        attack(game, julio, 'flagship')
        self.assertTrue(julio.ready)
        attack(game, julio, 'flagship')
        self.assertFalse(julio.ready)

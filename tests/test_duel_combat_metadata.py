"""Check exact-hull provenance and comparable native combat values."""
import json
from pathlib import Path
import unittest

from wows_training.duel_combat_metadata import COMBAT_PROFILES
from wows_training.duel_engine import catalog
from wows_training.duel_shell_metadata import SHELL_PROFILES
from wows_training.duel_tactics import profile


PACKAGE = Path(__file__).resolve().parents[1] / 'src/wows_training'


class DuelCombatMetadataTests(unittest.TestCase):
    def test_all_mounted_sonar_pingers_use_their_own_stock_module_reload(self):
        source = {sid: row['auxiliary_weapons']['sonar_ping'] for sid, row in COMBAT_PROFILES.items()
                  if 'sonar_ping' in row['auxiliary_weapons']}
        abilities = {card['ship_id']: gear for card in catalog() for gear in card.get('abilities', ())
                     if gear['key'] == 'sonar_ping'}
        self.assertEqual(source.keys(), abilities.keys())
        self.assertEqual(len(source), 18)
        for sid, seconds in (('4179015408', 20), ('3246831056', 2), ('4179015632', 7.5)):
            self.assertEqual(source[sid]['reload_s'], seconds)
        for sid, native in source.items():
            with self.subTest(ship_id=sid):
                self.assertTrue(native['component'])
                gear = abilities[sid]
                self.assertEqual(gear['reload_seconds'], native['reload_s'])
                self.assertEqual(gear['reload_turns'], 1)

    def test_shimakaze_uses_both_concealment_bonuses(self):
        stats = profile('4282267344', 'DD')
        self.assertEqual(stats['base_detect_km'], 6.9)
        self.assertEqual(stats['detect_km'], 5.589)
        self.assertEqual(f"{stats['detect_km']:.1f}", '5.6')
        self.assertEqual(stats['concealment'], 'high')

    def test_native_hull_and_gun_sources_match_exact_ids(self):
        combat = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
        shells = json.loads((PACKAGE / 'duel_shell_metadata.json').read_text(encoding='utf8'))
        for key in ('version', 'region', 'virtual_path', 'gameparams_sha256', 'crc32'):
            self.assertEqual(combat[key], shells[key])
        torpedoes = json.loads((PACKAGE / 'duel_torpedo_metadata.json').read_text(encoding='utf8'))
        self.assertEqual(combat['idx_sha256'], torpedoes['idx_sha256'])
        self.assertEqual(COMBAT_PROFILES.keys(), SHELL_PROFILES.keys())
        self.assertEqual(combat['coverage']['total'], len(SHELL_PROFILES))
        for ship_id, row in COMBAT_PROFILES.items():
            with self.subTest(ship_id=ship_id):
                shell = SHELL_PROFILES[ship_id]
                self.assertEqual(row['ship_index'], shell['ship_index'])
                self.assertTrue(row['hull_unit'])
                self.assertTrue(row['hull_component'])
                self.assertEqual(row['main_gun_status'], shell['status'])
                for name in ('speed_knots', 'detect_km', 'turning_radius_m', 'rudder_s'):
                    self.assertGreater(row[name], 0)
                if shell['status'] == 'verified':
                    self.assertEqual(row['artillery_unit'], shell['artillery_unit'])
                    self.assertGreater(row['reload_s'], 0)
                    self.assertGreater(row['sigma'], 0)
                else:
                    self.assertIsNone(row['reload_s'])
                    self.assertIsNone(row['sigma'])
                    self.assertIsNone(row['dispersion_10km_m'])

    def test_movement_preserves_turning_circle_independently_of_top_speed(self):
        fields = ('speed_knots', 'detect_km', 'turning_radius_m', 'rudder_s', 'reload_s', 'sigma')
        for ship_id, native_values in (
            ('4074649296', (35.7, 7.68, 830, 6.21, 3, 2)),   # Harugumo
            ('4179507152', (35, 7.37, 630, 6, 2.8, 2)),      # Daring
            ('4179507024', (44, 9.58, 740, 6.26, 7, 2)),     # Kleber
            ('4276041424', (27, 17.46, 900, 28.78, 30, 2.1)),  # Yamato
            ('4179572720', (23, 15.54, 850, 24.98, 40, 1.95)),  # Vermont
        ):
            with self.subTest(ship_id=ship_id):
                self.assertEqual(tuple(COMBAT_PROFILES[ship_id][key] for key in fields), native_values)

    def test_dispersion_uses_equal_distance_and_has_no_out_of_range_estimate(self):
        for ship_id, at_ten, at_fifteen in (
            ('4276041424', 156, 192),  # Yamato
            ('4179572720', 160, 210),  # Vermont
            ('3760141776', 155, 180),  # Slava
            ('3760142288', 132, 174),  # Thunderer
            ('4074649296', 90, None),  # Harugumo
        ):
            with self.subTest(ship_id=ship_id):
                row = COMBAT_PROFILES[ship_id]
                self.assertEqual(row['dispersion_10km_m'], at_ten)
                self.assertEqual(row['dispersion_15km_m'], at_fifteen)
        document = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
        validation = document['dispersion_port_validation']
        self.assertGreater(validation['comparable'], 100)
        self.assertEqual(validation['within_1m'], validation['comparable'])


if __name__ == '__main__':
    unittest.main()

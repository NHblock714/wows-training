"""Verify exact-hull coverage and cases that distinguish native types from names."""
from collections import Counter
import json
from pathlib import Path
import unittest

from wows_training.duel_shell_metadata import SHELL_PROFILES


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'src/wows_training'


class DuelShellMetadataTests(unittest.TestCase):
    def test_profiles_account_for_every_playable_hull_in_the_same_build(self):
        catalog = json.loads((PACKAGE / 'duel_hull_metadata.json').read_text(encoding='utf8'))
        document = json.loads((PACKAGE / 'duel_shell_metadata.json').read_text(encoding='utf8'))
        builds = json.loads((ROOT / 'ordinary_profiles' / f'ship_builds-{document["version"]}.json').read_text(
            encoding='utf8'))
        self.assertEqual(document['region'], 'ASIA')
        self.assertEqual(document['gameparams_sha256'], builds['gameparams_sha256'])
        self.assertEqual(document['idx_sha256'], builds['resource_index_sha256'])
        self.assertEqual({key: row['ship_index'] for key, row in SHELL_PROFILES.items()},
                         {row['ship_id']: index for index, row in catalog.items()})
        statuses = Counter(row['status'] for row in SHELL_PROFILES.values())
        self.assertEqual(document['coverage']['total'], len(catalog))
        self.assertEqual({key: document['coverage'][key] for key in statuses}, statuses)
        for ship_id, row in SHELL_PROFILES.items():
            with self.subTest(ship_id=ship_id):
                if row['status'] == 'verified':
                    self.assertGreater(row['gun_caliber'], 0)
                    self.assertTrue(row['artillery_unit'])
                    self.assertEqual(set(row['shell_types']), set(row['ammunition'].values()))
                    self.assertTrue(set(row['shell_types']) <= {'HE', 'AP', 'SAP'})
                else:
                    self.assertIsNone(row['gun_caliber'])
                    self.assertEqual(row['shell_types'], [])

    def test_ammunition_uses_the_native_main_battery_type(self):
        for ship_id, label, caliber, shells in (
            ('4074649296', '春云', 100, ['HE', 'AP']),
            ('4276041424', '大和', 460, ['HE', 'AP']),
            ('4179572720', '佛蒙特', 457, ['HE', 'AP']),
            ('4179507152', '果敢', 113, ['HE', 'AP']),
            ('3760076752', '德鲁伊', 127, ['AP']),
            ('4179539696', '威尼斯', 203, ['AP', 'SAP']),
            ('3655219184', '福雷斯特·谢尔曼', 127, ['HE', 'SAP']),
        ):
            with self.subTest(ship=label):
                row = SHELL_PROFILES[ship_id]
                self.assertEqual((row['gun_caliber'], row['shell_types']), (caliber, shells))
        self.assertEqual(SHELL_PROFILES['4179507152']['ammunition']['PBPA062_114MM_SAP_55LB'], 'AP')

    def test_stock_artillery_and_unknown_have_explicit_outcomes(self):
        kurfurst = SHELL_PROFILES['4179572528']
        self.assertEqual((kurfurst['artillery_unit'], kurfurst['gun_caliber']), ('PGUA914_B10_ART_STOCK', 406))
        self.assertEqual(SHELL_PROFILES['4074158064']['status'], 'not_fitted')
        self.assertNotIn('4189009168', SHELL_PROFILES)  # Dedicated event hull.



if __name__ == '__main__':
    unittest.main()

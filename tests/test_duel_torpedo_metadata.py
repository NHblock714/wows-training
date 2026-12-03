"""Keep checked-in game-client evidence and the playable Tier X roster aligned."""
import json
from pathlib import Path
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'src/wows_training'


class DuelTorpedoMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads((PACKAGE / 'duel_torpedo_metadata.json').read_text(encoding='utf8'))
        cls.ships = cls.document['ships']
        cls.by_index = {row['ship_index']: row for row in cls.ships.values()}

    def test_every_hull_has_a_source_record(self):
        hulls = json.loads((PACKAGE / 'duel_hull_metadata.json').read_text(encoding='utf8'))
        aa = json.loads((PACKAGE / 'duel_aa_metadata.json').read_text(encoding='utf8'))
        self.assertEqual(set(self.ships), {row['ship_id'] for row in hulls.values()})
        self.assertEqual(self.document['gameparams_sha256'], aa['gameparams_sha256'])
        self.assertEqual(len(self.document['assets_bin_sha256']), 64)
        for index, hull in hulls.items():
            with self.subTest(index=index):
                ship = self.by_index[index]
                self.assertEqual(bool(ship['profiles']), 'torpedo' in hull['weapon_types'])
                if not ship['profiles']:
                    self.assertEqual(ship['status'], 'not_fitted')
                    self.assertIsNone(ship['salvo_tubes'])
                    self.assertIsNone(ship['speed_knots'])
                    continue
                chosen = ship['profiles'][0]
                self.assertEqual(ship['salvo_tubes'], chosen['salvo_tubes'])
                self.assertEqual(ship['speed_knots'], chosen['speed_knots'])
                self.assertGreater(chosen['speed_knots'], 0)
                self.assertGreater(chosen['salvo_tubes'], 0)
                self.assertLessEqual(chosen['salvo_tubes'], chosen['tube_count'])

    def test_common_heading_and_native_submarine_group_prevent_double_counting(self):
        for index, tubes, total, speed in (
            ('PFSD210', 6, 12, 60),  # Mirrored GameParams arcs require the native hardpoint transform.
            ('PGSC110', 8, 16, 64),
            ('PJSC610', 20, 40, 86),
            ('PJSC014', 20, 40, 86),  # Earlier geometry uses HP_JGT_01 for GameParams' HP_JGT_1.
            ('PBSB210', 1, 2, 69),
            ('PASS210', 6, 10, 86),
        ):
            with self.subTest(index=index):
                selected = self.by_index[index]['profiles'][0]
                self.assertEqual((selected['salvo_tubes'], selected['tube_count'], selected['speed_knots']),
                                 (tubes, total, speed))
        self.assertEqual(self.by_index['PASS210']['profiles'][0]['loader_slots'], 2)

    def test_stock_ammo_variants_booster_and_deep_water_restrictions_are_retained(self):
        shimakaze = self.by_index['PJSD012']
        self.assertEqual([p['speed_knots'] for p in shimakaze['profiles']], [62, 67, 76])
        self.assertEqual(shimakaze['speed_knots'], 62)
        self.assertEqual(self.by_index['PJSD210']['reload_booster_options'][0]['boosted_reload_seconds'], 5)
        for index in ('PZSD110', 'PZSC110', 'PZSD510', 'PZSD910', 'PZSC710', 'PZSC910', 'PZSC730'):
            with self.subTest(index=index):
                self.assertTrue(self.by_index[index]['deep_water'])
                self.assertEqual(self.by_index[index]['excluded_target_classes'], ['DD', 'SS'])


if __name__ == '__main__':
    unittest.main()

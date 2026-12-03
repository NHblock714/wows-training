"""Verify native plate provenance and the boundary between raw and model values."""
import json
from pathlib import Path
import unittest

from wows_training.duel_armor_metadata import ARMOR_PROFILES
from wows_training.duel_shell_metadata import SHELL_PROFILES


PACKAGE = Path(__file__).resolve().parents[1] / 'src/wows_training'


class DuelArmorMetadataTests(unittest.TestCase):
    def test_every_hull_and_ammunition_type_matches_the_pinned_data(self):
        document = json.loads((PACKAGE / 'duel_armor_metadata.json').read_text(encoding='utf8'))
        shell_document = json.loads((PACKAGE / 'duel_shell_metadata.json').read_text(encoding='utf8'))
        for field in ('version', 'region', 'gameparams_sha256', 'idx_sha256', 'crc32'):
            self.assertEqual(document[field], shell_document[field])
        self.assertEqual(len(document['executable_sha256']), 64)
        self.assertEqual(ARMOR_PROFILES.keys(), SHELL_PROFILES.keys())
        for ship_id, row in ARMOR_PROFILES.items():
            with self.subTest(ship=ship_id):
                shell = SHELL_PROFILES[ship_id]
                self.assertEqual(row['ship_index'], shell['ship_index'])
                self.assertEqual(list(row['ammo']), shell['shell_types'])
                for category, ammo in row['ammo'].items():
                    self.assertEqual(shell['ammunition'][ammo['id']], category)
                    if category != 'AP':
                        self.assertGreater(ammo['penetration_mm'], 0)
                        self.assertEqual(ammo['penetration_source'], 'gameparams')
                    else:
                        self.assertEqual(ammo['penetration_source'], 'trajectory_estimate')
                        bands = ammo['penetration_by_band_mm']
                        self.assertGreaterEqual(bands['near'], bands['mid'])
                        self.assertGreaterEqual(bands['mid'], bands['far'])
                for zone in ('bow', 'midsection', 'side', 'citadel'):
                    plate = row['plates'].get(zone)
                    self.assertEqual(row[f'{zone}_mm'], plate['mm'] if plate else None)
                    if plate:
                        self.assertIn(plate['mm'], plate['verified_candidates_mm'])
                        self.assertEqual(plate['plate_id'] >> 16, plate['layer'])

    def test_mounted_armor_plates_and_missing_geometry(self):
        for ship_id, values in (
            ('4074649296', (19, 19, 19, None)),  # Harugumo
            ('4179507152', (19, 19, 19, None)),  # Daring
            ('4276041424', (32, 32, 410, 410)),  # Yamato
            ('4179572720', (32, 51, 406, 406)),  # Vermont
            ('4179539696', (25, 30, 40, 165)),  # Venezia
            ('4189009168', (None, None, None, None)),  # Avenger
        ):
            with self.subTest(ship=ship_id):
                row = ARMOR_PROFILES[ship_id]
                self.assertEqual(tuple(row[key] for key in ('bow_mm', 'midsection_mm', 'side_mm', 'citadel_mm')), values)
        yamato = ARMOR_PROFILES['4276041424']['plates']['citadel']
        self.assertEqual((yamato['plate_id'], yamato['material'], yamato['basis']), (65597, 'Cit_Belt', 'named_plate'))
        vermont = ARMOR_PROFILES['4179572720']['plates']['citadel']
        self.assertEqual((vermont['plate_id'], vermont['material'], vermont['basis']), (65640, 'Belt', 'belt_spans_verified_core'))
        bungo = next(row for row in ARMOR_PROFILES.values() if row['ship_index'] == 'PJSB210')['plates']
        self.assertEqual((bungo['midsection']['material'], bungo['midsection']['layer'], bungo['midsection']['mm']),
                         ('Cas_Belt', 1, 32))
        self.assertEqual((bungo['side']['material'], bungo['side']['layer'], bungo['side']['mm']), ('Cas_Belt', 2, 343))

    def test_native_ricochet_and_fuse_and_explicit_ap_distance_model(self):
        harugumo = ARMOR_PROFILES['4074649296']['ammo']
        self.assertEqual((harugumo['HE']['penetration_mm'], harugumo['HE']['fire_chance']), (30, .05))
        self.assertEqual(harugumo['AP']['fuse_threshold_mm'], 17)
        self.assertEqual(harugumo['AP']['penetration_range_km'], {'near': 5, 'mid': 10, 'far': 12.55})
        daring = ARMOR_PROFILES['4179507152']['ammo']['AP']
        self.assertEqual((daring['ricochet_start_deg'], daring['ricochet_always_deg'], daring['fuse_s']), (60, 67.5, .01))
        venezia = ARMOR_PROFILES['4179539696']['ammo']['SAP']
        self.assertEqual((venezia['penetration_mm'], venezia['ricochet_start_deg'], venezia['ricochet_always_deg']),
                         (54.9, 70, 80))
        yamato = ARMOR_PROFILES['4276041424']['ammo']['AP']['penetration_by_band_mm']
        slava = ARMOR_PROFILES['3760141776']['ammo']['AP']['penetration_by_band_mm']
        self.assertEqual(yamato, {'near': 767.8, 'mid': 670.6, 'far': 592.3})
        self.assertGreater(slava['far'], yamato['far'])


if __name__ == '__main__':
    unittest.main()

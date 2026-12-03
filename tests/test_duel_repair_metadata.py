"""Verify fitted repair caps, rate units and exact life-cycles on the pinned roster."""
import json
from pathlib import Path
import unittest

from wows_training.duel_repair_metadata import REPAIR_PROFILES, TIMED_PROFILES


PACKAGE = Path(__file__).resolve().parents[1] / 'src/wows_training'


class DuelRepairMetadataTests(unittest.TestCase):
    def test_roster_and_provenance_matches_native_combat(self):
        doc = json.loads((PACKAGE / 'duel_repair_metadata.json').read_text(encoding='utf8'))
        combat = json.loads((PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
        for key in ('version', 'region', 'gameparams_sha256', 'idx_sha256', 'crc32'):
            self.assertEqual(doc[key], combat[key])
        self.assertEqual(REPAIR_PROFILES.keys(), combat['ships'].keys())
        self.assertEqual(doc['coverage'], {'total': 273, 'fitted': 178, 'timed_choices': 7})
        for ship_id, row in REPAIR_PROFILES.items():
            with self.subTest(ship=ship_id):
                native = combat['ships'][ship_id]
                self.assertEqual(row['hull_unit'], native['hull_unit'])
                self.assertEqual(row['hull_component'], native['hull_component'])
                selected = row['selected']
                if selected is None:
                    self.assertEqual(row['status'], 'not_fitted')
                    continue
                self.assertEqual(selected['ordinary_fraction'], row['damage_caps']['ordinary_fraction'])
                self.assertEqual(selected['citadel_fraction'], row['damage_caps']['citadel_fraction'])
                self.assertEqual(selected['consumable_type'], 'regenCrew')
                self.assertIn(selected, [option for slot in row['slots'] for option in slot['choices']])

    def test_native_recovery_caps_rate_and_charge_are_distinct(self):
        cases = {
            '4276041424': ('B_Gold', .5, .1, .005, .14, 28, 80, 4),          # Yamato
            '4179539920': ('UK_CL_PREM', .5, .5, .02, .4, 20, 80, 3),       # Minotaur
            '4273911792': ('C_Gold', .5, .33, .005, .14, 28, 80, 3),        # Des Moines
            '3550393808': ('USSR_C_Sevastopol', .75, .5, .005, .3, 60, 120, 4),
            '3550361584': ('Laffey_heal', .6, None, .015, .3, 20, 80, 2),
            '4284429616': ('EUBB_Gold', .5, .1, .005, .14, 28, 80, 4),      # Thor
        }
        fields = ('variant', 'ordinary_fraction', 'citadel_fraction', 'restore_per_second_fraction',
                  'full_use_fraction', 'duration_s', 'cooldown_s', 'charges')
        for ship_id, expected in cases.items():
            with self.subTest(ship=ship_id):
                row = REPAIR_PROFILES[ship_id]['selected']
                self.assertEqual(tuple(row[key] for key in fields), expected)
                self.assertEqual(row['id'], 'PCY010_RegenCrewPremium')
        fixed = next(row['selected'] for row in REPAIR_PROFILES.values() if row['ship_index'] == 'PXSC016')
        self.assertEqual((fixed['restore_per_second_fraction'], fixed['restore_per_second_hp'], fixed['full_use_hp']),
                         (0, 1000, 15000))
        self.assertAlmostEqual(fixed['full_use_fraction'], 15000 / 85000)

    def test_mixed_slot_does_not_invent_an_equipped_repair(self):
        khabarovsk = next(row for row in REPAIR_PROFILES.values() if row['ship_index'] == 'PRSD110')
        choices = khabarovsk['slots'][0]['choices']
        self.assertEqual([c['consumable_type'] for c in choices], ['smokeGenerator', 'regenCrew'])
        self.assertEqual(khabarovsk['selected']['choice_index'], 1)
        self.assertIsNone(REPAIR_PROFILES['4252907504']['selected'])

    def test_all_live_timed_pools_preserve_native_categories_and_effects(self):
        expected = {
            '3550426576': ('timed_heal', 100, 14, 40, 'Sibir_heal'),
            '3550361584': ('timed_smoke', 80, 10, 30, 'Laffey_smoke'),
            '4252907504': ('timed_smoke', 200, 15, 20, 'US_DD2_10'),
            '4284429616': ('timed_boost', 135, 15, 30, 'EU_BB_10'),
            '4284396848': ('timed_boost', 180, 10, 20, 'EU_CA_VANADIS'),
            '3549869904': ('timed_spotter', 240, 20, 40, 'Surcouf_Spotter'),
            '4284364112': ('timed_gun_reload', 80, 1, 5, 'PAM_DD_High'),
        }
        self.assertEqual(TIMED_PROFILES.keys(), expected.keys())
        for ship_id, (key, capacity, minimum, cooldown, variant) in expected.items():
            with self.subTest(ship=ship_id):
                ability = TIMED_PROFILES[ship_id][key]
                self.assertEqual((ability['capacity_s'], ability['minimum_duration_s'], ability['cooldown_s'],
                                  ability['variant'], ability['capacity_regen_fraction']),
                                 (capacity, minimum, cooldown, variant, 0))
                self.assertEqual((ability['duration_s'], ability['charges']), (None, None))
        sibir = TIMED_PROFILES['3550426576']['timed_heal']
        self.assertEqual((sibir['minimum_use_fraction'], sibir['full_use_fraction'], sibir['full_use_hp']), (.07, .5, 54150))
        surcouf = TIMED_PROFILES['3549869904']['timed_spotter']
        self.assertEqual((surcouf['range_factor'], surcouf['dispersion_factor'], surcouf['buoyancy_states']), (1.2, 1, ['SURFACE']))
        self.assertEqual(TIMED_PROFILES['4284364112']['timed_gun_reload']['boost_fraction'], .5)
        self.assertEqual(TIMED_PROFILES['4284429616']['timed_boost']['boost_fraction'], .25)
        self.assertEqual(TIMED_PROFILES['4284396848']['timed_boost']['boost_fraction'], .3)
        for ship_id in ('3550361584', '4252907504'):
            self.assertEqual(TIMED_PROFILES[ship_id]['timed_smoke']['smoke_lifetime_s'], 5)


if __name__ == '__main__':
    unittest.main()

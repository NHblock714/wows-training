import random
import unittest
from unittest.mock import patch

from test_duel_equipment import battlefield
from test_duel_shells import forecast, strike
from wows_training import duel_shells as shells
from wows_training.duel_armor_metadata import ARMOR_PROFILES


LAURIA = 'ship_3760142064'
MINOTAUR = 'ship_4179539920'
BALAO = 'ship_4074158064'


class DuelShellInteractionTests(unittest.TestCase):
    def test_lauria_sap_pierces_minotaur_core_but_guard_covers_it(self):
        for guard, expected in ((False, 'citadel'), (True, 'penetration')):
            with self.subTest(guard=guard):
                game, blue, red = battlefield((LAURIA,), (MINOTAUR,))
                ship, target = blue[LAURIA], red[MINOTAUR]
                ship.hp = target.hp = 100
                target.lane, target.guard = 2, guard
                preview = forecast(game, ship, target)['shells']['SAP']
                self.assertEqual(preview['penetration_mm'], 114)
                self.assertEqual(preview['armor_mm'], 101)
                self.assertEqual(preview['armor_outcome'], expected)
                self.assertEqual(preview['armor_zone'], 'side' if guard else 'citadel')
                self.assertFalse(preview['can_ignite'])
                game.apply(0, strike(ship, target, 'SAP'))
                self.assertEqual(target.hp, preview['target_hp'])
                self.assertEqual(target.burn_turns, 0)

    def test_he_and_sap_keep_their_fixed_penetration_across_ranges(self):
        for own, shell, fixed in (('reef', 'HE', 34), (LAURIA, 'SAP', 114)):
            with self.subTest(shell=shell):
                _, blue, red = battlefield((own,), ('dawn',))
                ship, target = blue[own], red['dawn']
                target.guard = True
                for km in (2.5, 12, 19):
                    impact = shells.salvo(ship, target, shell, gap=0, distance_km=km, penetration_factor=2)
                    self.assertEqual(impact.penetration_mm, fixed)
                    self.assertFalse(impact.penetration_estimated)
                    if shell == 'HE':
                        self.assertEqual(impact.angle_deg, 85)
                        self.assertEqual(impact.ricochet_chance, 0)
                        self.assertNotEqual(impact.armor_outcome, 'ricochet')
                    else:
                        self.assertFalse(shells.can_ignite(target, shell, impact.points, impact))

    def test_verified_102_mm_he_reaches_the_101_mm_minotaur_core(self):
        kurfurst = 'ship_4179572528'
        game, blue, red = battlefield((kurfurst,), (MINOTAUR,))
        ship, target = blue[kurfurst], red[MINOTAUR]
        ship.hp = target.hp = 100
        target.lane = 2
        he = forecast(game, ship, target)['shells']['HE']
        self.assertEqual((he['armor_outcome'], he['armor_mm'], he['penetration_mm']),
                         ('citadel', 101, 102))
        self.assertTrue(he['can_ignite'])
        game.apply(0, strike(ship, target, 'HE'))
        self.assertEqual(target.hp, he['target_hp'])
        self.assertEqual(target.burn_turns, 1)

    def test_destroyer_and_submarine_never_receive_a_citadel_hit(self):
        for target_key in ('tide', BALAO):
            for own, shell in ((LAURIA, 'SAP'), ('dawn', 'AP'), ('reef', 'HE')):
                with self.subTest(target=target_key, shell=shell):
                    _, blue, red = battlefield((own,), (target_key,))
                    target = red[target_key]
                    self.assertIsNone(shells.armor_profile(target.spec.ship_id)['citadel_mm'])
                    shot = shells.salvo(blue[own], target, shell, gap=3, distance_km=1)
                    self.assertGreater(shot.points, 0)
                    self.assertNotEqual(shot.armor_outcome, 'citadel')

    def test_380_mm_destroyer_cap_includes_the_boundary_for_ap_and_sap(self):
        _, blue, red = battlefield((LAURIA,), ('tide',))
        ship, target = blue[LAURIA], red['tide']
        row = ARMOR_PROFILES[ship.spec.ship_id]
        for shell in ('AP', 'SAP'):
            for power in (3, 4, 5, 7):
                with self.subTest(shell=shell, power=power):
                    rounds = {**row['ammo'], shell: {**row['ammo'][shell], 'caliber_mm': 380}}
                    with patch.dict(ARMOR_PROFILES, {ship.spec.ship_id: {**row, 'ammo': rounds}}):
                        shot = shells.salvo(ship, target, shell, power=power, gap=3)
                    self.assertEqual((shot.armor_outcome, shot.points), ('overpen', (power+2)//3))
        rounds = {**row['ammo'], 'SAP': {**row['ammo']['SAP'], 'caliber_mm': 379}}
        with patch.dict(ARMOR_PROFILES, {ship.spec.ship_id: {**row, 'ammo': rounds}}):
            shot = shells.salvo(ship, target, 'SAP', power=7, gap=3)
        self.assertNotEqual(shot.armor_outcome, 'overpen')
        self.assertGreater(shot.points, 3)

    def test_belt_redirect_cannot_upgrade_a_weak_point_hit_to_a_citadel(self):
        game, blue, red = battlefield(('reef',), ('dawn',))
        ship, target = blue['reef'], red['dawn']
        ship.hp = target.hp = 100
        target.lane = 2
        for shell, expected in (('AP', 'overpen'), ('HE', 'penetration')):
            preview = forecast(game, ship, target)['shells'][shell]
            self.assertEqual(preview['primary_zone'], 'side')
            self.assertIn(preview['armor_zone'], ('midsection', 'superstructure'))
            self.assertEqual(preview['armor_outcome'], expected)
            self.assertGreater(preview['damage'], 0)
            self.assertLess(preview['damage'], ship.salvo_power)

    def test_preview_reports_native_ricochet_interval_without_advancing_rng(self):
        for own, shell, expected in (('meridian', 'AP', (45, 60)), ('reef', 'AP', (60, 67.5)),
                                     (MINOTAUR, 'AP', (60, 75)), ('estuary', 'SAP', (70, 80))):
            with self.subTest(ship=own, shell=shell):
                game, blue, red = battlefield((own,), ('dawn',))
                ship, target = blue[own], red['dawn']
                ship.hp = target.hp = 100
                target.lane, target.guard = 2, True
                before = game._rng.getstate()
                first = forecast(game, ship, target)['shells'][shell]
                self.assertEqual(first, forecast(game, ship, target)['shells'][shell])
                self.assertEqual(before, game._rng.getstate())
                self.assertEqual((first['ricochet_start_deg'], first['ricochet_always_deg']), expected)
                start, always = expected
                for angle, chance in ((start-1, 0), (start, 0), ((start+always)/2, .5),
                                      (always, 1), (always+1, 1)):
                    self.assertEqual(shells._bounce_chance(angle, start, always), chance)
                if own == 'meridian':
                    self.assertAlmostEqual(first['ricochet_chance'], 7/15)
                    shot = shells.salvo(ship, target, shell, gap=2)
                    self.assertEqual(shot.resolve(shell, random.Random(1)).armor_outcome, 'ricochet')
                    self.assertEqual(shot.resolve(shell, random.Random(2)).armor_outcome, 'penetration')

    def test_ap_samples_interpolate_at_cross_sector_distance(self):
        _, blue, red = battlefield(('dawn',), ('solstice',))
        ship, target = blue['dawn'], red['solstice']
        def pen(km):
            return shells.salvo(ship, target, 'AP', distance_km=km, gap=3).penetration_mm
        self.assertGreater(pen(15), pen(20))
        self.assertGreater(pen(20), pen(25))
        self.assertAlmostEqual(pen(18.75), (pen(17.5)+pen(20))/2, delta=.06)

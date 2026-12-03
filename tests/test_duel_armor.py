import unittest
from unittest.mock import patch

from test_duel_equipment import ability, battlefield, next_side
from test_duel_shells import forecast, strike
from wows_training.duel_armor_metadata import ARMOR_PROFILES


_AP = dict(penetration_by_band_mm={'near': 510, 'mid': 450, 'far': 350},
           ricochet_start_deg=45, ricochet_always_deg=60, fuse_threshold_mm=76)
_HE = dict(penetration_mm=21, fire_chance=.06)
_SAP = dict(penetration_mm=96, ricochet_start_deg=70, ricochet_always_deg=80)


def supplies(card, **rounds):
    return {card.spec.ship_id: {'ammo': rounds}}


def plate(card, *, bow, side, core, midsection=None):
    return {card.spec.ship_id: dict(bow_mm=bow, midsection_mm=side if midsection is None else midsection,
                                   side_mm=side, citadel_mm=core)}


class DuelArmorTests(unittest.TestCase):
    def test_pinned_ship_data_changes_real_matchups(self):
        for own, enemy, shell, lane, outcome in (
            ('citadel', 'dawn', 'AP', 0, 'ricochet'),
            ('dawn', 'citadel', 'AP', 0, 'penetration'),
            ('dawn', 'dawn', 'AP', 3, 'citadel'),
            ('tide', 'dawn', 'HE', 0, 'shatter'),
        ):
            with self.subTest(attacker=own, target=enemy, shell=shell, lane=lane):
                game, blue, red = battlefield((own,), (enemy,))
                shooter, target = blue[own], red[enemy]
                target.lane = lane
                detail = forecast(game, shooter, target)['shells'][shell]
                self.assertTrue(detail['armor_verified'])
                self.assertEqual(detail['armor_outcome'], outcome)
                game.apply(0, strike(shooter, target, shell))
                self.assertEqual(target.hp, detail['target_hp'])
                if shell == 'HE':
                    self.assertTrue(detail['can_ignite'])
                    self.assertEqual(target.burn_turns, 1)

    def test_ap_ricochet_overmatch_and_light_hull_overpenetration(self):
        for shooter_key, target_type, bow, expected in (
            ('citadel', 'solstice', 32, (0, 'ricochet', 'ap_ricochet')),
            ('dawn', 'solstice', 32, (6, 'penetration', 'ap_overmatch')),
            ('dawn', 'tide', 19, (2, 'overpen', 'ap_overpen')),
        ):
            with self.subTest(shooter=shooter_key, target=target_type):
                game, blue, red = battlefield((shooter_key,), (target_type,))
                shooter, target = blue[shooter_key], red[target_type]
                data = {**supplies(shooter, AP=_AP), **plate(target, bow=bow, side=40, core=None)}
                with patch.dict(ARMOR_PROFILES, data, clear=True):
                    result = forecast(game, shooter, target)['shells']['AP']
                    self.assertEqual((result['damage'], result['armor_outcome'], result['effect']), expected)
                    self.assertEqual((result['armor_zone'], result['angle_deg']), ('bow', 60))
                    self.assertTrue(result['armor_verified'] and result['penetration_estimated'])
                    game.apply(0, strike(shooter, target, 'AP'))
                    self.assertEqual((shooter.hp, target.hp), (result['attacker_hp'], result['target_hp']))

    def test_fourth_lane_core_hit_and_guard_suppression(self):
        game, blue, red = battlefield(('dawn',), ('solstice',))
        shooter, target = blue['dawn'], red['solstice']
        data = {**supplies(shooter, AP=_AP), **plate(target, bow=32, midsection=80, side=100, core=347)}
        with patch.dict(ARMOR_PROFILES, data, clear=True):
            for lane, expected in ((1, ('mid', 40, 'midsection', 'penetration')),
                                   (2, ('far', 20, 'side', 'penetration')),
                                   (3, ('far', 0, 'citadel', 'citadel'))):
                target.lane = lane
                detail = forecast(game, shooter, target)['shells']['AP']
                self.assertEqual(tuple(detail[field] for field in ('range_band', 'angle_deg', 'armor_zone', 'armor_outcome')),
                                 expected)
            target.guard = True
            self.assertEqual(forecast(game, shooter, target)['shells']['AP']['armor_zone'], 'side')
            target.guard = False
            detail = forecast(game, shooter, target)['shells']['AP']
            self.assertEqual((detail['damage'], detail['armor_mm'], detail['penetration_mm']), (8, 347, 350))
            game.apply(0, strike(shooter, target, 'AP'))
            self.assertEqual(target.hp, detail['target_hp'])

    def test_ap_shatters_if_it_cannot_penetrate_exterior_plate(self):
        game, blue, red = battlefield(('dawn',), ('solstice',))
        shooter, target = blue['dawn'], red['solstice']
        target.lane = 1
        data = {**supplies(shooter, AP=_AP), **plate(target, bow=32, side=400, core=425)}
        with patch.dict(ARMOR_PROFILES, data, clear=True):
            detail = forecast(game, shooter, target)['shells']['AP']
            self.assertGreater(detail['armor_effective_mm'], detail['armor_mm'])
            self.assertEqual((detail['damage'], detail['armor_outcome']), (0, 'shatter'))

    def test_sap_penetration_uses_exact_surface_plate_and_keeps_light_cap(self):
        for target_key, bow, expected in (('solstice', 32, (8, 'penetration', 'sap_deep_penetration')),
                                          ('tide', 19, (3, 'overpen', 'sap_overpen')),
                                          ('meridian', 110, (0, 'shatter', 'sap_shatter'))):
            with self.subTest(target=target_key):
                colombo = 'ship_4179572464'
                game, blue, red = battlefield((colombo,), (target_key,))
                shooter, target = blue[colombo], red[target_key]
                data = {**supplies(shooter, SAP=_SAP), **plate(target, bow=bow, side=140, core=None)}
                with patch.dict(ARMOR_PROFILES, data, clear=True):
                    detail = forecast(game, shooter, target)['shells']['SAP']
                    self.assertEqual((detail['damage'], detail['armor_outcome'], detail['effect']), expected)
                    self.assertEqual(detail['penetration_mm'], 96)
                    self.assertFalse(detail['penetration_estimated'])

    def test_ap_and_sap_require_strictly_more_than_every_overmatch_threshold(self):
        examples = ((460, 32, False, 33), (431, 30, False, 31), (406, 27, True, 29), (380, 25, True, 27))
        colombo = 'ship_4179572464'
        for caliber, original_plate, neighbor_bypass, next_resistant in examples:
            for shell, shooter_key, native_ammo in (('AP', 'dawn', _AP), ('SAP', colombo, _SAP)):
                game, blue, red = battlefield((shooter_key,), ('solstice',))
                shooter, target = blue[shooter_key], red['solstice']
                for mm, gun, bypass in ((original_plate, caliber, True), (original_plate + 1, caliber, neighbor_bypass),
                                        (next_resistant, caliber, False),
                                        (original_plate, original_plate * 143 / 10, False),
                                        (original_plate, original_plate * 143 / 10 + .001, True)):
                    with self.subTest(shell=shell, caliber=gun, plate=mm):
                        ammo = dict(native_ammo, caliber_mm=gun, ricochet_start_deg=45, ricochet_always_deg=60)
                        data = {**supplies(shooter, **{shell: ammo}), **plate(target, bow=mm, side=80, core=None)}
                        with patch.dict(ARMOR_PROFILES, data, clear=True):
                            detail = forecast(game, shooter, target)['shells'][shell]
                        self.assertEqual(detail['overmatch'], bypass)
                        self.assertEqual(detail['armor_outcome'], 'penetration' if bypass else 'ricochet')

    def test_sap_overmatch_still_shatters_and_uses_the_destroyer_damage_cap(self):
        colombo = 'ship_4179572464'
        for enemy, mm, penetration in (('solstice', 32, 31.9), ('tide', 19, 19)):
            with self.subTest(target=enemy):
                game, blue, red = battlefield((colombo,), (enemy,))
                shooter, target = blue[colombo], red[enemy]
                ammo = dict(_SAP, caliber_mm=460, penetration_mm=penetration,
                            ricochet_start_deg=45, ricochet_always_deg=60)
                data = {**supplies(shooter, SAP=ammo), **plate(target, bow=mm, side=80, core=None)}
                with patch.dict(ARMOR_PROFILES, data, clear=True):
                    detail = forecast(game, shooter, target)['shells']['SAP']
                    game.apply(0, strike(shooter, target, 'SAP'))
                self.assertTrue(detail['overmatch'])
                self.assertEqual(detail['damage'], (shooter.salvo_power + 2) // 3 if enemy == 'tide' else 0)
                self.assertEqual(detail['armor_outcome'], 'overpen' if enemy == 'tide' else 'shatter')
                self.assertEqual(target.hp, detail['target_hp'])

    def test_pinned_vermont_uses_three_distinct_exterior_plates(self):
        game, blue, red = battlefield(('dawn',), ('solstice',))
        attacker, target = blue['dawn'], red['solstice']
        for gap, expected in enumerate((('bow', 32, 60), ('midsection', 51, 40), ('midsection', 51, 20), ('midsection', 51, 0))):
            target.lane = gap
            detail = forecast(game, attacker, target)['shells']['HE']
            self.assertTrue(detail['armor_verified'])
            self.assertFalse(detail['overmatch'])
            self.assertEqual(detail['primary_zone'], 'side' if gap >= 2 else None)
            self.assertEqual(tuple(detail[key] for key in ('armor_zone', 'armor_mm', 'angle_deg')), expected)

    def test_he_shatter_can_burn_once_and_is_cancelable_with_damage_control(self):
        for chance, use_dcp in ((.06, False), (.06, True), (0, False)):
            with self.subTest(fire_chance=chance, use_dcp=use_dcp):
                game, blue, red = battlefield(('tide',), ('meridian',))
                shooter, target = blue['tide'], red['meridian']
                data = {**supplies(shooter, HE=dict(_HE, fire_chance=chance)),
                        **plate(target, bow=27, side=100, core=120)}
                with patch.dict(ARMOR_PROFILES, data, clear=True):
                    result = forecast(game, shooter, target)['shells']['HE']
                    self.assertEqual((result['damage'], result['armor_outcome'], result['can_ignite']),
                                     (0, 'shatter', bool(chance)))
                    game.apply(0, strike(shooter, target, 'HE'))
                    self.assertEqual((target.hp, target.burn_turns), (target.spec.hp, int(bool(chance))))
                    next_side(game)
                    if use_dcp:
                        ability(game, target, 'hull_dcp')
                    next_side(game)
                    self.assertEqual((target.hp, target.burn_turns),
                                     (target.spec.hp - int(bool(chance) and not use_dcp), 0))

    def test_suppressed_penetrating_he_and_unfired_he_cannot_burn_target(self):
        for initiative in (False, True):
            with self.subTest(initiative=initiative):
                game, blue, red = battlefield(('tide',), ('meridian',))
                shooter, target = blue['tide'], red['meridian']
                data = {**supplies(shooter, HE=_HE), **plate(target, bow=27 if initiative else 19, side=80, core=None)}
                with patch.dict(ARMOR_PROFILES, data, clear=True):
                    if initiative:
                        target.equipment.initiative_prepared = True
                        result = forecast(game, shooter, target)['shells']['HE']
                        self.assertEqual((result['canceled_shot'], result['can_ignite']), ('attacker', False))
                    else:
                        defender = game._players[1]
                        defender.reserve = 1
                        trap = next(c for c in defender.deck + defender.hand if c.spec.key == 'smoke')
                        (defender.deck if trap in defender.deck else defender.hand).remove(trap)
                        defender.trap = trap
                    game.apply(0, strike(shooter, target, 'HE'))
                    if not initiative:
                        game.apply(1, dict(type='react'))
                    self.assertEqual((target.hp, target.burn_turns), (target.spec.hp, 0))

    def test_unknown_plate_keeps_fallback_and_discloses_missing_evidence(self):
        game, blue, red = battlefield(('tide',), ('dusk',))
        shooter, target = blue['tide'], red['dusk']
        with patch.dict(ARMOR_PROFILES, supplies(shooter, HE=_HE), clear=True):
            result = forecast(game, shooter, target)['shells']['HE']
            self.assertEqual((result['damage'], result['armor_outcome'], result['armor_verified']),
                             (2, 'fallback', False))
            self.assertIsNone(result['armor_mm'])

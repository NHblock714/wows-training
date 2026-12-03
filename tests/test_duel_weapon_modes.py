"""Exercise each fitted weapon mode through the live duel command path."""
import json
from pathlib import Path
import unittest

from test_duel_equipment import ability, battlefield, next_side
from test_duel_shells import forecast, strike
from wows_training.duel_weapon_modes import WEAPON_MODE_PROFILES


_PACKAGE = Path(__file__).resolve().parents[1] / 'src/wows_training'
_BARBIANO = 'ship_3550361328'
_TOGASA = 'ship_3529455312'
_TAEJONG = 'ship_3529422032'
_HAWAII = 'ship_3539908592'
_GOLD_HAWAII = 'ship_3330193392'
_OREGON = 'ship_3550427120'
_BAZAN = 'ship_3760076208'


def controls(card, key='weapon_mode'):
    return next(item for item in card.view()['abilities'] if item['key'] == key)


def shot(game, source, target, kind):
    return forecast(game, source, target)['shells'][kind]


class DuelWeaponModesTests(unittest.TestCase):
    def test_extract_matches_exact_native_hull_versions(self):
        data = json.loads((_PACKAGE / 'duel_weapon_mode_metadata.json').read_text(encoding='utf8'))
        combat = json.loads((_PACKAGE / 'duel_combat_metadata.json').read_text(encoding='utf8'))
        for key in ('version', 'region', 'gameparams_sha256', 'idx_sha256', 'crc32'):
            self.assertEqual(data[key], combat[key])
        found = {row['ship_index']: row['shots_count'] for row in WEAPON_MODE_PROFILES.values()}
        self.assertEqual(found, {'PISD710': 1, 'PJSB730': 1, 'PJSB910': 1, 'PZSC730': 1,
                                 'PASC720': 1, 'PASC920': 1, 'PASB710': 2, 'PSSC110': 2, 'PSSB710': 2,
                                 'PASD710': 3, 'PSSD510': 3})

    def test_barbiano_uses_actual_enhanced_sap_thickness_and_loses_followup(self):
        game, blue, red = battlefield((_BARBIANO,), ('solstice',))
        attacker, target = blue[_BARBIANO], red['solstice']
        normal = shot(game, attacker, target, 'SAP')
        self.assertEqual((normal['penetration_mm'], normal['armor_outcome']), (26, 'shatter'))
        ability(game, attacker, 'weapon_mode')
        self.assertTrue(controls(attacker)['mode_active'])
        active = shot(game, attacker, target, 'SAP')
        self.assertEqual((active['penetration_mm'], active['armor_outcome']), (34, 'penetration'))
        self.assertEqual(attacker.view()['shell_types'], ['SAP'])
        self.assertNotEqual(game.bot_action().get('ability'), 'weapon_mode')
        # Keep both hulls for the next-turn repetition check.
        target.hp = attacker.hp = 20
        game.apply(0, strike(attacker, target, 'SAP'))
        next_side(game)
        next_side(game)
        self.assertTrue(attacker.view()['ready'])
        self.assertEqual(shot(game, attacker, target, 'SAP')['sustained_bonus'], 0)
        ability(game, attacker, 'weapon_mode')
        self.assertEqual(shot(game, attacker, target, 'SAP')['sustained_bonus'], 0)

    def test_togasa_models_krupp_and_slower_reload_without_burst(self):
        game, blue, red = battlefield((_TOGASA,), ('solstice',))
        attacker, target = blue[_TOGASA], red['solstice']
        target.lane = 1
        base = shot(game, attacker, target, 'AP')
        ability(game, attacker, 'weapon_mode')
        modified = shot(game, attacker, target, 'AP')
        self.assertAlmostEqual(modified['penetration_mm'] / base['penetration_mm'], 1.28, places=2)
        self.assertEqual(modified['weapon_damage_bonus'], 1)
        self.assertEqual(attacker.view()['attack'], attacker.spec.attack)
        game.apply(0, strike(attacker, 'flagship', 'HE'))
        self.assertTrue(controls(attacker)['mode_active'])
        next_side(game)
        next_side(game)
        self.assertTrue(attacker.view()['ready'])
        self.assertEqual(attacker.retaliation, attacker.salvo_power)
        next_side(game)
        next_side(game)
        self.assertTrue(attacker.view()['ready'])

    def test_taejong_and_both_hawaii_have_real_range_caps_and_projectiles(self):
        for key, count, range_km, round_id in (
            (_TAEJONG, 1, 9, 'PZPA111_127MM_AP_TAEJONG_ALT'),
            (_HAWAII, 2, 12.47841, 'PAPA233_127MM_AP_HAWAII_ALT'),
            (_GOLD_HAWAII, 2, 12.47841, 'PAPA233_127MM_AP_HAWAII_ALT'),
        ):
            with self.subTest(ship=key):
                game, blue, red = battlefield((key,), ('solstice', 'reef', 'dawn'))
                attacker, target = blue[key], red['solstice']
                expected = 3 if key == _TAEJONG else 4
                self.assertEqual(len({a['target'] for a in game.legal_actions(0) if a['type'] == 'attack'}), expected)
                ability(game, attacker, 'weapon_mode')
                stats = controls(attacker)
                self.assertEqual(stats['native']['range_km'], range_km)
                legal = {a['target'] for a in game.legal_actions(0) if a['type'] == 'attack' and a['target'] != 'flagship'}
                self.assertEqual(len(legal), count)
                self.assertEqual(shot(game, attacker, target, 'AP')['projectile_id'], round_id)
                if key != _TAEJONG:
                    self.assertEqual(shot(game, attacker, target, 'AP')['weapon_damage_bonus'], -1)
                    self.assertTrue(shot(game, attacker, target, 'HE')['weapon_fire_limited'])
                    self.assertFalse(shot(game, attacker, target, 'HE')['can_ignite'])
                    target.hp = attacker.hp = 20
                    game.apply(0, strike(attacker, target, 'HE'))
                    next_side(game)
                    next_side(game)
                    self.assertEqual(shot(game, attacker, target, 'HE')['sustained_bonus'], 1)
                    self.assertTrue(shot(game, attacker, target, 'HE')['can_ignite'])

    def test_oregon_spends_real_enhanced_ap_only_on_burst_and_retains_standard_ap(self):
        game, blue, red = battlefield((_OREGON,), ('solstice',))
        attacker, target = blue[_OREGON], red['solstice']
        stock = shot(game, attacker, target, 'AP')
        self.assertEqual(stock['projectile_id'], 'PAPA209_457MM_AP_OREGON_SH')
        self.assertEqual(controls(attacker, 'burst')['special_ammo_remaining'], 72)
        ability(game, attacker, 'burst')
        improved = shot(game, attacker, target, 'AP')
        self.assertEqual(improved['projectile_id'], 'PAPA211_457MM_AP_OREGON_ALT')
        self.assertGreater(improved['penetration_mm'], stock['penetration_mm'])
        self.assertEqual(shot(game, attacker, target, 'HE')['projectile_id'], 'PAPA210_457MM_HE_OREGON_ALT')
        self.assertEqual(controls(attacker, 'burst')['special_ammo_remaining'], 72)
        # Fire a burst at the flagship without sinking either test ship.
        game._players[1].hp = 100
        game.apply(0, strike(attacker, 'flagship', 'AP'))
        self.assertEqual(controls(attacker, 'burst')['special_ammo_remaining'], 60)
        next_side(game)
        next_side(game)
        next_side(game)
        next_side(game)
        attacker.equipment.special_mode_ammo = 0
        ability(game, attacker, 'burst')
        self.assertEqual(shot(game, attacker, target, 'AP')['projectile_id'], 'PAPA209_457MM_AP_OREGON_SH')
        game.apply(0, strike(attacker, 'flagship', 'HE'))
        self.assertEqual(controls(attacker, 'burst')['special_ammo_remaining'], 0)

    def test_bazan_native_dispersion_changes_the_real_aim_plan(self):
        game, blue, red = battlefield((_BAZAN,), ('foam', 'daring'))
        attacker, target = blue[_BAZAN], red['daring']
        normal = shot(game, attacker, target, 'HE')
        self.assertEqual((normal['accuracy'], normal['aim_penalty']), ('ordinary', 1))
        ability(game, attacker, 'burst')
        active = shot(game, attacker, target, 'HE')
        self.assertEqual(controls(attacker, 'burst')['native']['dispersion_factor'], .9)
        self.assertEqual((active['accuracy'], active['aim_penalty']), ('precise', 0))


if __name__ == '__main__':
    unittest.main()

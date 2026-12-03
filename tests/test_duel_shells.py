import unittest
from unittest.mock import patch

from test_duel_equipment import ability, battlefield, next_side
from wows_training.duel_armor_metadata import ARMOR_PROFILES


def strike(attacker, target, shell):
    return dict(type='attack', card=attacker.uid, target=target if isinstance(target, str) else target.uid, shell=shell)


def forecast(game, attacker, target):
    return game.view(0)['attack_previews'][attacker.uid][target if isinstance(target, str) else target.uid]


@patch.dict(ARMOR_PROFILES, {}, clear=True)
class DuelShellTests(unittest.TestCase):
    """The existing point balance is the fallback when plate evidence is unavailable."""
    def test_mounted_shells_are_authoritative_and_legacy_commands_use_default(self):
        game, blue, red = battlefield(('dawn', 'ship_4273977328'), ('solstice',))
        shooter, carrier, target = blue['dawn'], blue['ship_4273977328'], red['solstice']
        self.assertEqual((shooter.view()['shell_types'], shooter.view()['gun_caliber']), (['AP', 'HE'], 460))
        self.assertEqual((carrier.view()['shell_types'], carrier.view()['gun_caliber']), ([], None))
        options = [a for a in game.legal_actions(0) if a.get('target') == target.uid and a['type'] == 'attack']
        self.assertEqual(options, [strike(shooter, target, 'AP'), strike(shooter, target, 'HE')])
        revision = game.revision
        with self.assertRaises(ValueError):
            game.apply(0, strike(shooter, target, 'SAP'))
        self.assertEqual(game.revision, revision)
        game.apply(0, dict(type='attack', card=shooter.uid, target=target.uid))
        self.assertEqual(game.history[-1], (0, strike(shooter, target, 'AP')))
        self.assertEqual((shooter.hp, target.hp), (0, 2))

    def test_ap_broadside_is_blocked_by_guard_and_preserves_ordinary_retaliation(self):
        game, blue, red = battlefield(('dawn',), ('tide', 'solstice'))
        shooter, target = blue['dawn'], red['solstice']
        choices = forecast(game, shooter, target)['shells']
        self.assertEqual((choices['AP']['damage'], choices['AP']['modifier'], choices['AP']['effect']),
                         (8, 2, 'ap_citadel'))
        self.assertEqual((choices['HE']['damage'], choices['HE']['modifier'], choices['HE']['can_ignite']),
                         (4, -1, True))
        self.assertEqual(choices['AP']['retaliation'], choices['HE']['retaliation'])
        target.guard = True
        self.assertEqual(forecast(game, shooter, target)['shells']['AP']['damage'], shooter.salvo_power)
        target.guard = False
        target.hp -= 1
        preview = forecast(game, shooter, target)['shells']['AP']
        game.apply(0, strike(shooter, target, 'AP'))
        self.assertEqual((shooter.hp, target.hp), (preview['attacker_hp'], preview['target_hp']))
        self.assertEqual((shooter.hp, target.hp), (0, 0))

    def test_shell_selection_distinguishes_light_and_heavy_sap_and_overpenetration(self):
        for name, shell, modifier, effect in (
            ('estuary', 'SAP', 1, 'sap_penetration'),
            ('ship_4179572464', 'SAP', -1, 'sap_overpen'),
            ('dawn', 'AP', -1, 'ap_overpen'),
        ):
            game, blue, red = battlefield((name,), ('tide',))
            shooter, target = blue[name], red['tide']
            with self.subTest(shooter=shooter.spec.name, shell=shell):
                detail = forecast(game, shooter, target)['shells'][shell]
                self.assertEqual((detail['damage'], detail['modifier'], detail['effect']),
                                 (shooter.salvo_power + modifier, modifier, effect))
        game, blue, red = battlefield(('estuary',), ('meridian',))
        red['meridian'].hp = 12
        game._players[0].energy = 0
        self.assertEqual(game.bot_action(), strike(blue['estuary'], red['meridian'], 'SAP'))

    def test_heavy_sap_penetrates_cruisers_and_battleships_without_ignoring_defenses(self):
        heavy, medium = 'ship_4179572464', 'estuary'
        for own, enemy, modifier, effect, mitigation in (
            (heavy, 'solstice', 1, 'sap_deep_penetration', 3),
            (medium, 'solstice', 0, None, 3),
            (heavy, 'meridian', 1, 'sap_deep_penetration', 0),
            (medium, 'meridian', 1, 'sap_penetration', 0),
            (heavy, 'ship_4273977328', 0, None, 0),
        ):
            game, blue, red = battlefield((own,), (enemy,))
            shooter, target = blue[own], red[enemy]
            if enemy == 'solstice':
                target.guard = True
                target.equipment.smoke = 'short_smoke'
            with self.subTest(shooter=shooter.spec.name, target=target.spec.name):
                detail = forecast(game, shooter, target)['shells']['SAP']
                self.assertEqual((detail['damage'], detail['modifier'], detail['effect']),
                                 (shooter.salvo_power + modifier - mitigation, modifier, effect))
                game.apply(0, strike(shooter, target, 'SAP'))
                self.assertEqual((shooter.hp, target.hp), (detail['attacker_hp'], detail['target_hp']))

    def test_he_fires_once_on_next_owner_end_and_native_damage_control_cancels_it(self):
        for use_dcp in (False, True):
            with self.subTest(use_dcp=use_dcp):
                game, blue, red = battlefield(('tide',), ('meridian',))
                shooter, target = blue['tide'], red['meridian']
                preview = forecast(game, shooter, target)['shells']['HE']
                self.assertTrue(preview['can_ignite'])
                game.apply(0, strike(shooter, target, 'HE'))
                self.assertEqual((target.hp, target.burn_turns), (preview['target_hp'], 1))
                next_side(game)
                self.assertEqual(target.hp, preview['target_hp'])
                if use_dcp:
                    ability(game, target, 'hull_dcp')
                    self.assertEqual(target.equipment.charges['hull_dcp'], 1)
                next_side(game)
                self.assertEqual((target.hp, target.burn_turns), (preview['target_hp'] - int(not use_dcp), 0))
        game, blue, red = battlefield(('tide',), ('solstice',))
        target = red['solstice']
        target.burn_turns = 2
        game.apply(0, strike(blue['tide'], target, 'HE'))
        self.assertEqual(target.burn_turns, 2)

    def test_mitigation_and_flagships_do_not_ignite(self):
        game, blue, red = battlefield(('tide',), ('daring',))
        shooter, target = blue['tide'], red['daring']
        target.equipment.smoke = 'short_smoke'
        preview = forecast(game, shooter, target)['shells']['HE']
        self.assertEqual((preview['damage'], preview['can_ignite']), (0, False))
        game.apply(0, strike(shooter, target, 'HE'))
        self.assertEqual((target.hp, target.burn_turns), (target.spec.hp, 0))

        game, blue, red = battlefield(('tide',), ('meridian',))
        shooter, target = blue['tide'], red['meridian']
        defender = game._players[1]
        defender.reserve = 1
        trap = next(c for c in defender.deck + defender.hand if c.spec.key == 'smoke')
        (defender.deck if trap in defender.deck else defender.hand).remove(trap)
        defender.trap = trap
        self.assertTrue(forecast(game, shooter, target)['shells']['HE']['can_ignite'])
        game.apply(0, strike(shooter, target, 'HE'))
        game.apply(1, dict(type='react'))
        self.assertEqual((target.hp, target.burn_turns), (target.spec.hp, 0))

        game, blue, _ = battlefield(('dawn',), ('solstice',))
        shooter = blue['dawn']
        for preview in forecast(game, shooter, 'flagship')['shells'].values():
            self.assertEqual((preview['damage'], preview['retaliation'], preview['modifier'], preview['can_ignite']),
                             (shooter.salvo_power, 0, 0, False))
        game.apply(0, strike(shooter, 'flagship', 'HE'))
        self.assertEqual(game.view(0)['players'][1]['hp'], game._players[1].max_hp - shooter.salvo_power)

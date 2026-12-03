import unittest

from test_duel_equipment import ability, battlefield, end_before_impact, next_side
from test_duel_native_gear import available, gear, TE
from test_duel_shells import forecast, strike
from wows_training.duel_engine import CATALOG, _Card
from wows_training.duel_fleet_catalog import HULLS
from wows_training.duel_instruction_rules import INSTRUCTIONS


JULY = 'ship_4284364112'
IRIZAR = 'ship_3550393680'
LATOUCHE = 'ship_3539908432'
SEPTEMBER = 'ship_3550426448'
CALVI = 'ship_4179015408'
NEW_JERSEY = 'ship_3518969840'
PEREZ = 'ship_3539940688'
ARCHERFISH = 'ship_3549870064'
PAMPA = 'ship_3550360912'


class NativeInstructionTests(unittest.TestCase):
    def test_all_fitted_instruction_records_and_true_automatic_modes_are_public(self):
        mounted = {h['ship_index']: k for k, h in HULLS.items() if 'combat_instruction' in h['abilities']}
        self.assertEqual(set(mounted), set(INSTRUCTIONS))
        self.assertEqual(len(mounted), 17)
        self.assertEqual({idx for idx, rule in INSTRUCTIONS.items() if rule.automatic},
                         {'PFSD820', 'PVSD010', 'PISS110', 'PASS710'})
        for idx, key in mounted.items():
            card = _Card(key, CATALOG[key], CATALOG[key].hp)
            detail = gear(card, 'combat_instruction')
            self.assertEqual(detail.get('hotkey'), None if INSTRUCTIONS[idx].automatic else 'F')

    def test_kleber_te_automatically_readies_on_threshold_without_changing_gear(self):
        game, blue, red = battlefield((TE,), ('dusk',))
        card, target = blue[TE], red['dusk']
        target.lane = 0
        eq = card.equipment
        eq.instruction_progress = 2
        eq.cooldowns['hull_dcp'] = 2
        self.assertFalse(available(game, card, 'combat_instruction'))
        game.apply(0, strike(card, target, 'AP'))
        self.assertTrue(card.ready)
        self.assertEqual((eq.instruction_progress, eq.cooldowns['hull_dcp']), (0, 2))
        self.assertTrue(any(event.get('automatic') for event in game.view(0)['events']))

    def test_july_ap_bonus_waits_until_a_real_second_salvo_is_available(self):
        for arm in (False, True):
            with self.subTest(arm=arm):
                game, blue, red = battlefield((JULY,), ('dusk', 'meridian'))
                card, target = blue[JULY], red['dusk']
                target.lane = 1
                red['meridian'].lane = 0
                card.equipment.instruction_progress = 2
                if arm:
                    ability(game, card, 'timed_gun_reload')
                game.apply(0, strike(card, target, 'AP'))
                self.assertFalse(available(game, card, 'combat_instruction'))
                if not arm:
                    self.assertEqual(card.equipment.instruction_progress, 3)
                    self.assertFalse(card.equipment.instruction_active)
                    next_side(game)
                    next_side(game)
                detail = forecast(game, card, red['meridian'])['shells']['AP']
                self.assertTrue(card.equipment.instruction_active)
                self.assertEqual(detail['instruction_bonus'], int(detail['armor_outcome'] not in ('ricochet', 'shatter')))
                game.apply(0, strike(card, red['meridian'], 'AP'))
                self.assertEqual(card.equipment.instruction_progress, 0)
                self.assertFalse(card.equipment.instruction_active)

    def test_irizar_boosts_measured_ap_penetration_and_extends_secondary_range(self):
        game, blue, red = battlefield((IRIZAR,), ('dawn', 'dusk'))
        card, target, far = blue[IRIZAR], red['dawn'], red['dusk']
        target.lane, far.lane = 1, 3
        command = dict(type='ability', card=card.uid, ability='secondary', target=far.uid)
        self.assertNotIn(command, game.legal_actions(0))
        before = forecast(game, card, target)['shells']['AP']
        card.equipment.instruction_progress = 4
        ability(game, card, 'combat_instruction')
        after = forecast(game, card, target)['shells']['AP']
        self.assertAlmostEqual(after['penetration_mm'], before['penetration_mm']*2)
        self.assertIn(command, game.legal_actions(0))
        game.apply(0, command)
        self.assertEqual(far.hp, far.spec.hp-2)

    def test_latouche_penetrates_a_bow_its_normal_secondary_could_not(self):
        game, blue, red = battlefield((LATOUCHE,), ('solstice',))
        card, target = blue[LATOUCHE], red['solstice']
        ability(game, card, 'secondary', target)
        self.assertEqual(target.hp, target.spec.hp)
        card.equipment.instruction_progress = 3
        ability(game, card, 'combat_instruction')
        target.equipment.evading = True
        ability(game, card, 'secondary', target)
        self.assertEqual(target.hp, target.spec.hp-1)

    def test_september_citadel_charges_more_and_ricochet_does_not_charge(self):
        for lane, expected in ((0, 0), (3, 3)):
            with self.subTest(lane=lane):
                game, blue, red = battlefield((SEPTEMBER,), ('solstice',))
                card, target = blue[SEPTEMBER], red['solstice']
                target.lane = lane
                detail = forecast(game, card, target)['shells']['AP']
                self.assertEqual(detail['armor_outcome'], 'citadel' if lane else 'ricochet')
                game.apply(0, strike(card, target, 'AP'))
                self.assertEqual(card.equipment.instruction_progress, expected)

    def test_calvi_auto_advances_torpedo_and_grants_one_free_move(self):
        game, blue, red = battlefield((CALVI,), ('dusk',))
        card, target = blue[CALVI], red['dusk']
        target.lane = 1
        eq = card.equipment
        eq.instruction_progress, eq.cooldowns['torpedo'] = 1, 2
        game.apply(0, strike(card, target, 'SAP'))
        self.assertEqual((eq.instruction_progress, eq.cooldowns['torpedo']), (0, 1))
        self.assertTrue(eq.free_reposition)
        game._players[0].energy = 0
        game.apply(0, dict(type='reposition', card=card.uid, lane=3))
        self.assertFalse(eq.free_reposition)
        self.assertFalse(any(act['type'] == 'reposition' for act in game.legal_actions(0)))

    def test_support_grants_up_to_double_charge_and_distinct_repair(self):
        for source in (NEW_JERSEY, PEREZ):
            with self.subTest(source=source):
                game, blue, red = battlefield((source, 'tide'), ('reef', 'dusk'))
                card, ally, opponent = blue[source], blue['tide'], red['reef']
                opponent.lane = 0
                eq = card.equipment
                card.hp -= 2
                eq.opening_wait.clear()  # This support interaction takes place after the initial 90 seconds.
                ability(game, card, 'support_repair', card)
                self.assertEqual((eq.instruction_progress, card.hp), (1, card.spec.hp-1))
                ally.attacked, ally.ready = True, False
                ability(game, card, 'support_main', ally)
                self.assertEqual(eq.instruction_progress, 3)
                self.assertTrue(ally.ready)
                ability(game, ally, 'torpedo', opponent)
                reload_turns = gear(ally, 'torpedo')['reload_turns']
                ability(game, card, 'support_auxiliary', ally)
                self.assertEqual((eq.instruction_progress, ally.equipment.cooldowns['torpedo']), (4, reload_turns - 2))
                opponent.equipment.evading = True
                ability(game, card, 'combat_instruction')
                details = forecast(game, card, opponent)['shells']
                self.assertEqual((details['AP']['instruction_bonus'], details['AP']['aim_penalty']), (1, 0))
                self.assertEqual(details['HE']['instruction_bonus'], 0)
                capped = forecast(game, card, red['dusk'])['shells']['AP']
                self.assertEqual((capped['armor_outcome'], capped['instruction_bonus']), ('overpen', 0))

    def test_support_cannot_reset_sonar_ping_as_a_consumable_or_auxiliary_reload(self):
        balao = 'ship_4074158064'
        game, blue, red = battlefield((NEW_JERSEY, balao), ('dusk', 'tide'))
        support, sub = blue[NEW_JERSEY], blue[balao]
        support.equipment.opening_wait.clear()
        ability(game, sub, 'sonar_ping', red['dusk'])
        ability(game, sub, 'torpedo', red['dusk'])
        initial_reload = gear(sub, 'torpedo')['reload_turns']
        ability(game, support, 'support_repair', sub)
        self.assertEqual(sub.equipment.cooldowns['torpedo'], initial_reload)
        ability(game, support, 'support_auxiliary', sub)
        self.assertEqual(sub.equipment.cooldowns['torpedo'], initial_reload - 2)
        second_ping = dict(type='ability', card=sub.uid, ability='sonar_ping', target=red['tide'].uid)
        self.assertNotIn(second_ping, game.legal_actions(0))
        next_side(game)
        self.assertEqual(sub.equipment.cooldowns['sonar_ping'], 0)
        next_side(game)
        game.apply(0, second_ping)

    def test_archerfish_exposure_and_actual_torpedo_hit_automatically_reload(self):
        game, blue, red = battlefield((ARCHERFISH,), ('tide',))
        card, target = blue[ARCHERFISH], red['tide']
        ability(game, card, 'torpedo', target)
        eq = card.equipment
        next_side(game)
        game.apply(1, strike(target, card, 'AP'))
        self.assertEqual(eq.instruction_progress, 1)
        eq.cooldowns['hull_dcp'] = 3  # Leave a system cooling when the torpedoes arrive.
        end_before_impact(game, 1)
        next_side(game)
        self.assertFalse(available(game, card, 'combat_instruction'))
        self.assertEqual((eq.instruction_progress, eq.cooldowns['torpedo']), (0, 0))
        self.assertTrue(any(e.get('automatic') and e['card'] == card.uid for e in game.view(0)['events']))

    def test_pampa_hidden_end_and_torpedo_hit_fill_actual_manual_meter(self):
        game, blue, red = battlefield((PAMPA,), ('dusk',))
        card, target = blue[PAMPA], red['dusk']
        eq = card.equipment
        ability(game, card, 'smoke', card)
        ability(game, card, 'torpedo', target)
        next_side(game)
        self.assertEqual(eq.instruction_progress, 1)
        end_before_impact(game, 1)
        next_side(game)
        self.assertGreaterEqual(eq.instruction_progress, 2)
        self.assertEqual(gear(card, 'combat_instruction')['hotkey'], 'F')

import unittest

from test_duel_equipment import ability, battlefield, next_side
from test_duel_shells import forecast, strike
from wows_training import duel_recovery as recovery
from wows_training.duel_engine import CATALOG, _Card


BUNGO = 'ship_4074714832'
WISCONSIN = 'ship_3529455600'
SIBIR = 'ship_3550426576'
LIBERTAD = 'ship_4284429648'
LAFFEY = 'ship_3550361584'
TE = 'ship_3435018064'
SAN_MARTIN = 'ship_4179539280'


def gear(card, key):
    return next(item for item in card.view()['abilities'] if item['key'] == key)


def available(game, card, key):
    return any(a.get('ability') == key and a['card'] == card.uid for a in game.legal_actions(game.actor))


class NativeGearTests(unittest.TestCase):
    def test_bungo_spotter_compensates_aim_and_extends_effective_fire_at_range(self):
        game, blue, red = battlefield((BUNGO,), ('daring',))
        shooter, target = blue[BUNGO], red['daring']
        target.lane = 3
        target.equipment.evading = True
        native = gear(shooter, 'precision_spotter')['native']
        self.assertEqual((native['uses'], native['dispersion_factor'], native['range_factor']), (5, .8, 1.1))
        before = forecast(game, shooter, target)['shells']['HE']
        self.assertGreater(before['aim_penalty'], 0)
        ability(game, shooter, 'precision_spotter')
        detail = forecast(game, shooter, target)['shells']['HE']
        self.assertEqual((detail['artillery_support'], detail['spotter_bonus'], detail['aim_penalty']),
                         ('precision_spotter', 1, 0))
        game.apply(0, strike(shooter, target, 'HE'))
        self.assertEqual(target.hp, detail['target_hp'])
        self.assertFalse(shooter.equipment.precision_spotter)

    def test_wisconsin_main_hits_charge_reload_without_refilling_uses(self):
        game, blue, red = battlefield((WISCONSIN,), ('dusk',))
        shooter, target = blue[WISCONSIN], red['dusk']
        eq = shooter.equipment
        eq.instruction_progress = 2
        eq.cooldowns['repair_party'] = 2
        uses = eq.charges['repair_party']
        self.assertFalse(available(game, shooter, 'combat_instruction'))
        game.apply(0, strike(shooter, target, 'AP'))
        self.assertEqual(gear(shooter, 'combat_instruction')['charge_progress'], 3)
        self.assertIn('combat_instruction_ready', {s['key'] for s in shooter.view()['statuses']})
        ability(game, shooter, 'combat_instruction')
        self.assertEqual((eq.instruction_progress, eq.cooldowns['repair_party'], eq.charges['repair_party']), (0, 1, uses))
        self.assertTrue(shooter.ready)
        self.assertFalse(available(game, shooter, 'combat_instruction'))
        next_side(game)
        self.assertFalse(eq.instruction_active)

    def test_sibir_charges_from_secondaries_and_real_incoming_shots(self):
        game, blue, red = battlefield((SIBIR,), ('tide', 'meridian', 'solstice'))
        ship, incoming = blue[SIBIR], red['tide']
        ability(game, ship, 'secondary', incoming)
        self.assertEqual(ship.equipment.instruction_progress, 2)
        game.apply(0, strike(ship, red['meridian'], 'HE'))
        self.assertEqual(ship.equipment.instruction_progress, 2)
        next_side(game)
        game.apply(1, strike(incoming, ship, 'AP'))
        self.assertEqual(ship.equipment.instruction_progress, 3)
        next_side(game)
        target = red['solstice']
        incoming.lane = 3
        target.lane = 0
        ability(game, ship, 'secondary', target)
        self.assertEqual(ship.equipment.instruction_progress, 4)
        target.lane = 2
        self.assertGreater(forecast(game, ship, target)['shells']['AP']['aim_penalty'], 0)
        ability(game, ship, 'combat_instruction')
        detail = forecast(game, ship, target)['shells']['AP']
        self.assertEqual((detail['artillery_support'], detail['spotter_bonus'], detail['aim_penalty']),
                         ('combat_instruction', 0, 0))
        game.apply(0, strike(ship, target, 'AP'))
        self.assertFalse(ship.equipment.instruction_active)

    def test_libertad_enhanced_secondary_can_reach_beyond_normal_lanes(self):
        game, blue, red = battlefield((LIBERTAD,), ('tide', 'solstice'))
        ship, near, far = blue[LIBERTAD], red['tide'], red['solstice']
        near.lane, far.lane = 0, 3
        far.hp = ship.hp = 16  # Both ships must survive the opening gun exchange.
        game.apply(0, strike(ship, far, 'AP'))
        self.assertEqual(ship.equipment.instruction_progress, 2)
        ability(game, ship, 'secondary', near)
        self.assertEqual(ship.equipment.instruction_progress, 2)
        next_side(game)
        game.apply(1, strike(near, ship, 'AP'))
        self.assertEqual(ship.equipment.instruction_progress, 3)
        next_side(game)
        command = dict(type='ability', card=ship.uid, ability='secondary', target=far.uid)
        self.assertNotIn(command, game.legal_actions(0))
        ship.equipment.instruction_progress = 4
        ship.equipment.cooldowns['secondary'] = 1
        ability(game, ship, 'combat_instruction')
        self.assertEqual(ship.equipment.cooldowns['secondary'], 0)
        before = far.hp
        game.apply(0, command)
        self.assertEqual(far.hp, max(0, before-2))

    def test_verified_reload_only_families_and_distinct_editions(self):
        for key, resets_gun in ((SAN_MARTIN, False), ('ship_3309254640', True)):
            with self.subTest(key=key):
                game, blue, _ = battlefield((key,), ('dusk',))
                ship = blue[key]
                eq = ship.equipment
                eq.instruction_progress = 3
                eq.cooldowns['hull_dcp'] = 2
                ship.attacked, ship.ready = True, False
                ability(game, ship, 'combat_instruction')
                self.assertEqual(ship.ready, resets_gun)
                self.assertEqual(eq.cooldowns['hull_dcp'], 1)
        jersey = _Card('new_jersey', CATALOG['ship_3518969840'], CATALOG['ship_3518969840'].hp)
        self.assertEqual(gear(jersey, 'combat_instruction')['instruction_effect'], 'ap_accuracy')

    def test_incomplete_instruction_decays_after_idle_own_cycle_but_full_waits(self):
        game, blue, _ = battlefield((WISCONSIN,), ('dusk',))
        equipment = blue[WISCONSIN].equipment
        equipment.instruction_progress, equipment.instruction_updated = 2, True
        next_side(game)
        next_side(game)
        self.assertEqual(equipment.instruction_progress, 2)
        next_side(game)
        next_side(game)
        self.assertEqual(equipment.instruction_progress, 1)
        equipment.instruction_progress = 3
        next_side(game)
        next_side(game)
        self.assertEqual(equipment.instruction_progress, 3)

    def test_laffey_shared_smoke_stock_distinct_repairs_and_auxiliary_cooldown(self):
        game, blue, red = battlefield((LAFFEY,), ('dusk',))
        ship, target = blue[LAFFEY], red['dusk']
        eq = ship.equipment
        ability(game, ship, 'timed_smoke')
        self.assertEqual(gear(ship, 'timed_smoke')['duration_remaining'], 80)
        ability(game, ship, 'torpedo', target)
        self.assertEqual((gear(ship, 'timed_smoke')['duration_remaining'], eq.personal_smoke, eq.hidden),
                         (60, 'short_smoke', True))
        self.assertEqual(eq.cooldowns['torpedo'], 7)
        ability(game, ship, 'auxiliary_support')
        self.assertEqual(eq.cooldowns['torpedo'], 6)
        next_side(game)
        next_side(game)
        self.assertTrue(gear(ship, 'timed_smoke')['timed_active'])
        ship.hp = 1
        expected = recovery.repair_amount(ship, native=True)
        ability(game, ship, 'specialized_repair')
        self.assertEqual(ship.hp, 1+expected)
        self.assertEqual(gear(ship, 'timed_smoke')['duration_remaining'], 40)
        next_side(game)
        next_side(game)
        next_side(game)
        self.assertEqual(gear(ship, 'timed_smoke')['duration_remaining'], 20)
        next_side(game)
        next_side(game)
        self.assertEqual(gear(ship, 'timed_smoke')['duration_remaining'], 0)
        self.assertFalse(gear(ship, 'timed_smoke')['timed_active'])

    def test_laffey_auxiliary_aa_forecast_and_first_raid_share_the_same_strength(self):
        game, blue, red = battlefield((LAFFEY,), ('flight',))
        ship = blue[LAFFEY]
        aa = ship.view()['aa']
        ability(game, ship, 'auxiliary_support')
        self.assertEqual(gear(ship, 'auxiliary_support')['native']['aa_progress_bonus'], 1.67)
        shot = ship.view()['aa_effective']
        self.assertEqual(shot, min(4, aa+1))
        next_side(game)
        ability(game, red['flight'], 'flight', ship)
        event = next(e for e in game.view(0)['events'] if e['type'] == 'aa_fire')
        self.assertEqual((event['aa'], event['exposure']), (shot, shot % 4))
        self.assertEqual(ship.view()['aa_effective'], aa)
        self.assertFalse(ship.equipment.auxiliary_aa)

    def test_verified_burst_shots_have_f_without_reducing_counterfire(self):
        for key, count in (('burst', 2), (LAFFEY, 3), ('ship_3760076208', 3), ('ship_3550427120', 2),
                           ('ship_3550426544', 2)):
            with self.subTest(key=key):
                game, blue, red = battlefield((key,), ('dusk',))
                ship, target = blue[key], red['dusk']
                target.lane = 3
                base, counter = ship.attack, ship.retaliation
                self.assertEqual(gear(ship, 'burst')['native']['shots_count'], count)
                self.assertEqual(gear(ship, 'burst')['hotkey'], 'F')
                ability(game, ship, 'burst')
                self.assertEqual((ship.attack, ship.retaliation), (base + count, counter))
                if key == 'ship_3550427120':
                    self.assertFalse(any(a['type'] == 'attack' and a['target'] == target.uid for a in game.legal_actions(0)))
                ability(game, ship, 'burst')
                self.assertEqual((ship.attack, ship.equipment.reloading), (base, 0))

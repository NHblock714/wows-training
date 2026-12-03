from fractions import Fraction
import unittest
from unittest.mock import patch

from test_duel_engine import card_to
from test_duel_equipment import ability, battlefield, next_side
from wows_training import duel_recovery as recovery
from wows_training.duel_fleet_catalog import HULLS


def named(index):
    return next(key for key, hull in HULLS.items() if hull['ship_index'] == index)


CONQUEROR = named('PBSB110')
SIBIR = named('PRSB710')


class RecoveryTests(unittest.TestCase):
    def test_conqueror_actual_native_rate_and_ordinary_cap_keep_small_carry(self):
        game, own, _ = battlefield((CONQUEROR,), ('tide',))
        ship = own[CONQUEROR]
        max_hp = ship.hp
        game._hit(1, 0, ship, 4, source='main', impact='cannon', armor_outcome='penetration')
        state = ship.view()['recovery']
        self.assertEqual((state['ordinary_fraction'], state['citadel_fraction']), (.75, .1))
        self.assertAlmostEqual(state['full_use_cap'], max_hp*.4)
        self.assertEqual((state['damage']['ordinary'], state['recoverable']['ordinary']), (4, 3))
        first = recovery.repair_amount(ship, native=True)
        self.assertEqual(first, int(Fraction(2, 5)*max_hp))
        self.assertEqual(ship.hp, max_hp-4)
        ability(game, ship, 'repair_party')
        self.assertEqual(ship.hp, max_hp-4+first)
        self.assertEqual(recovery.repair_ship(ship, native=True), 3-first)
        self.assertEqual((ship.hp, recovery.repair_work(ship)), (max_hp-1, 0))
        self.assertEqual(ship.view()['recovery']['damage']['ordinary'], 1)

    def test_core_damage_stays_mostly_ineligible_but_fire_and_deep_flood_repair_at_full_rate(self):
        game, own, _ = battlefield((CONQUEROR,), ('tide',))
        ship = own[CONQUEROR]
        game._hit(1, 0, ship, 4, source='main', impact='cannon', armor_outcome='citadel')
        self.assertEqual(recovery.repair_work(ship), Fraction(2, 5))
        self.assertEqual(recovery.repair_ship(ship, native=True), 0)
        self.assertAlmostEqual(ship.view()['recovery']['partial_hp'], .4)
        for impact in ('fire', 'flood'):
            game._hit(1, 0, ship, 1, source='dot', impact=impact)
            self.assertEqual(recovery.repair_work(ship), Fraction(1))
            self.assertEqual(recovery.repair_ship(ship, native=True), 1)
        entries = [entry for entry in game.view(0)['events'] if entry.get('damage_bucket')]
        self.assertEqual([entry['damage_bucket'] for entry in entries], ['citadel', 'dot', 'dot'])

    def test_light_ap_overpenetration_preserves_all_recovery(self):
        game, own, _ = battlefield((CONQUEROR,), ('tide',))
        ship = own[CONQUEROR]
        game._hit(1, 0, ship, 1, source='main', impact='cannon', armor_outcome='overpen')
        view = ship.view()['recovery']
        self.assertEqual((view['damage']['ordinary'], view['recoverable']['ordinary']), (1, 1))
        self.assertEqual(recovery.repair_ship(ship, native=True), 1)

    def test_direct_repair_card_spends_permanent_wounds_and_can_clear_fractional_work(self):
        # An empty honor slot brings a second repair order into a legal deck.
        game, own, _ = battlefield((CONQUEROR,), ('tide',), achievements=((), ()))
        ship = own[CONQUEROR]
        game._hit(1, 0, ship, 4, source='main', impact='cannon', armor_outcome='citadel')
        game._hit(1, 0, ship, 1, source='main', impact='cannon', armor_outcome='penetration')
        recovery.repair_ship(ship, seconds=2, native=True)
        order = card_to(game, 0, 'repair')
        game.apply(0, dict(type='play', card=order.uid, target=ship.uid))
        state = ship.view()['recovery']
        self.assertEqual(ship.hp, ship.spec.hp-2)
        self.assertAlmostEqual(state['heal_potential'], 1.15)
        self.assertEqual(recovery.repair_ship(ship, native=True), 1)
        order = card_to(game, 0, 'repair')
        game.apply(0, dict(type='play', card=order.uid, target=ship.uid))
        self.assertEqual((ship.hp, ship.injuries.missing(), recovery.repair_work(ship)), (ship.spec.hp, 0, 0))

    def test_sibir_slices_use_actual_pool_duration_and_survive_withdrawal(self):
        game, own, _ = battlefield((SIBIR,), ('tide',))
        ship = own[SIBIR]
        game._hit(1, 0, ship, 3, source='fire', impact='fire')
        paid = Fraction(ship.spec.hp*7, 100)
        self.assertEqual(recovery.repair_work(ship, seconds=14), paid)
        one = recovery.repair_ship(ship, native=True, seconds=14)
        expected_carry = paid-one
        self.assertEqual(ship.injuries.pending, expected_carry)
        prior = ship.view()['recovery']
        game.apply(0, dict(type='withdraw', card=ship.uid))
        next_side(game)
        next_side(game)
        self.assertIn(ship, game._players[0].hand)
        self.assertEqual(ship.view()['recovery'], prior)
        game._players[0].energy = 7
        game.apply(0, dict(type='play', card=ship.uid))
        self.assertEqual(recovery.repair_ship(ship, native=True, seconds=14), int(paid+expected_carry))

    def test_fixed_native_hp_rate_uses_the_native_hull_hp_denominator(self):
        game, own, _ = battlefield((CONQUEROR,), ('tide',))
        ship = own[CONQUEROR]
        # Fixed-HP repair is a supported input even when the current card roster only fits percentage heals.
        source = recovery.REPAIR_PROFILES[ship.spec.ship_id]
        fixed = dict(source['selected'], restore_per_second_fraction=0, restore_per_second_hp=1000, duration_s=15)
        with patch.dict(recovery.REPAIR_PROFILES, {ship.spec.ship_id: dict(source, native_max_hp=85000, selected=fixed)}):
            game._hit(1, 0, ship, 3, source='fire', impact='fire')
            self.assertEqual(recovery.repair_work(ship), Fraction(ship.spec.hp*3, 17))

    def test_sibir_paid_turn_windows_apply_the_actual_fraction_only_on_settlement(self):
        game, own, _ = battlefield((SIBIR,), ('tide',))
        ship = own[SIBIR]
        game._hit(1, 0, ship, 3, source='fire', impact='fire')
        initial = ship.hp
        ability(game, ship, 'timed_heal')
        self.assertEqual((ship.hp, ship.equipment.timed_remaining['timed_heal']), (initial, 100))
        first = recovery.repair_amount(ship, native=True, seconds=20)
        next_side(game)
        self.assertEqual((ship.hp, ship.equipment.timed_remaining['timed_heal']), (initial+first, 80))
        next_side(game)
        second = recovery.repair_amount(ship, native=True, seconds=20)
        next_side(game)
        self.assertEqual((ship.hp, ship.equipment.timed_remaining['timed_heal']), (initial+first+second, 60))

    def test_last_ten_seconds_pay_for_one_full_repair_window_in_preview_and_settlement(self):
        from dataclasses import replace
        game, own, _ = battlefield((SIBIR,), ())
        ship = own[SIBIR]
        ship.hp = 10
        ship.spec = replace(ship.spec, hp=10)
        game._hit(1, 0, ship, 6, source='fire', impact='fire')
        ability(game, ship, 'timed_heal')
        ship.equipment.timed_remaining['timed_heal'] = 90  # Exercise a partial final window.
        for remaining in (70, 50, 30, 10, 0):
            before = ship.hp
            recovery_view = ship.view()['recovery']
            self.assertEqual((recovery_view['timed_window_seconds'], recovery_view['next_full_use']),
                             (20, 1))
            game.apply(0, dict(type='reposition', card=ship.uid, lane=1 if ship.lane == 0 else 0))
            self.assertEqual(ship.view()['recovery']['timed_window_seconds'], 20)
            self.assertEqual(ship.equipment.timed_remaining['timed_heal'], remaining)
            next_side(game)
            self.assertEqual(ship.hp-before, 1)
            next_side(game)
        self.assertEqual(ship.view()['recovery']['timed_window_seconds'], 0)
        self.assertEqual(ship.view()['recovery']['next_full_use'], 0)

    def test_charged_repair_cooldown_decrements_once_per_own_cycle(self):
        game, own, _ = battlefield((CONQUEROR,), ())
        ship = own[CONQUEROR]
        game._hit(1, 0, ship, 3, source='fire', impact='fire')
        ability(game, ship, 'repair_party')
        party = next(g for g in ship.view()['abilities'] if g['key'] == 'repair_party')
        self.assertEqual((party['cooldown_unit'], party['cooldown_turns']), ('owner_turn', 2))
        for expected in (2, 1, 1, 0):
            next_side(game)
            self.assertEqual(ship.equipment.cooldowns['repair_party'], expected)

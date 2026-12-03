import random
import unittest
from copy import deepcopy

from test_duel_equipment import battlefield, end_before_impact, next_side
from wows_training.duel_conquest import ConquestGame, Passage
from wows_training.duel_fleet_catalog import HULLS
from wows_training import duel_torpedoes as torpedoes


KITAKAMI = 'ship_3655251664'


def shot(ship, *lanes):
    return dict(type='ability', card=ship.uid, ability='torpedo', lanes=list(lanes))


def switch(ship):
    return dict(type='ability', card=ship.uid, ability='torpedo_switch')


def battery(ship):
    return torpedoes.profile(ship)['battery']


class TorpedoBatteryTests(unittest.TestCase):
    def test_only_the_fitted_battery_can_switch_and_stock_ammo_is_used_elsewhere(self):
        old = next(k for k, hull in HULLS.items() if hull['ship_index'] == 'PJSC014')
        game, blue, _ = battlefield((KITAKAMI, old, 'dusk'), ())
        kit = blue[KITAKAMI]
        self.assertEqual([a for a in game.legal_actions(0) if a.get('ability') == 'torpedo_switch'], [switch(kit)])
        for key in (old, 'dusk'):
            self.assertEqual(len(torpedoes.profile(blue[key])['ammo_options']), 1)
            self.assertNotIn('battery', torpedoes.profile(blue[key]))
        normal, deep = torpedoes.profile(kit)['ammo_options']
        self.assertEqual((normal['range_km'], normal['speed_knots'], normal['native_max_damage'], normal['damage_by_width']),
                         (12, 86, 11833, [2, 1, 1]))
        self.assertEqual((deep['range_km'], deep['speed_knots'], deep['native_max_damage'], deep['damage_by_width']),
                         (20, 67, 20967, [3, 2, 1]))
        self.assertEqual((deep['excluded_target_classes'], normal['arrival_turns'], deep['arrival_turns']), (['CA','DD','SS'], 1, 2))

    def test_switch_and_partial_salvos_preserve_one_continuous_reload_queue(self):
        game, blue, _ = battlefield(('reef', KITAKAMI), ())
        kit = blue[KITAKAMI]
        command = game._players[0].energy
        game.apply(0, shot(kit, 0, 1, 2))
        self.assertEqual(game._players[0].energy, command-1)
        self.assertEqual(battery(kit)['ready_launchers'], 2)
        self.assertNotIn(shot(kit, 1), game.legal_actions(0))
        game.apply(0, switch(kit))
        self.assertEqual(game._players[0].energy, command-1)
        self.assertNotIn(switch(kit), game.legal_actions(0))
        self.assertEqual((battery(kit)['switch_remaining_turns'], battery(kit)['reload_remaining_s']), (1, 81))
        wave = game.view(0)['torpedo_waves'][0]
        self.assertEqual((wave['ammo_name'], wave['range_km'], wave['speed_knots'], wave['damage']), ('普通鱼雷', 12, 86, 1))
        self.assertNotIn('深水', str(game.view(1)['events']))
        for _ in range(2):
            next_side(game)
        self.assertEqual((battery(kit)['ready_launchers'], battery(kit)['reload_remaining_s']), (2, 41))
        self.assertNotIn(shot(kit, 0, 1, 2), game.legal_actions(0))
        game.apply(0, shot(kit, 2, 3))
        self.assertEqual(battery(kit)['ready_launchers'], 0)
        # Re-selecting ordinary torpedoes cannot replenish spent launchers or change an in-flight wave.
        game.apply(0, switch(kit))
        self.assertEqual(game.view(0)['torpedo_waves'][0]['ammo_name'], '深水鱼雷')
        for remaining in (21, 1, 62):
            next_side(game)
            self.assertEqual(battery(kit)['reload_remaining_s'], remaining)
        self.assertEqual(battery(kit)['ready_launchers'], 1)
        next_side(game)
        self.assertEqual(battery(kit)['reload_remaining_s'], 42)
        self.assertIn(shot(kit, 0), game.legal_actions(0))
        self.assertNotIn(shot(kit, 0, 1), game.legal_actions(0))
        game.apply(0, dict(type='withdraw', card=kit.uid))
        for _ in range(4):
            next_side(game)
        self.assertEqual((battery(kit)['ready_launchers'], battery(kit)['reload_remaining_s']), (2, 43))

    def test_deepwater_checks_the_class_present_at_impact_and_middle_belt(self):
        carrier = next(k for k, hull in HULLS.items() if hull['ship_class'] == 'CV')
        game, blue, red = battlefield((KITAKAMI,), ('reef', 'tide', 'dawn', carrier))
        kit = blue[KITAKAMI]
        game.apply(0, switch(kit))
        for _ in range(2):
            next_side(game)
        for lane in range(4):
            self.assertIn(shot(kit, lane), game.legal_actions(0))
        game.apply(0, shot(kit, 1, 2))
        end_before_impact(game, 1)
        next_side(game)
        self.assertEqual(red['tide'].hp, red['tide'].spec.hp)
        # Full unrounded two-lane strike is 20967/7000*.75; 55% belt turns it into one point.
        damage = next(e for e in game.view(0)['events'] if e['type'] == 'hit' and e.get('wave_id'))
        self.assertEqual((damage['target'], damage['amount'], damage['torpedo_section'],
                          damage['torpedo_protection_pct']), (red['dawn'].uid, 1, 'midship', 55))
        game.apply(0, shot(kit, 0))
        end_before_impact(game, 1)
        # A carrier swaps into the lane held at launch by an immune cruiser.
        game.apply(1, dict(type='reposition', card=red[carrier].uid, lane=0))
        next_side(game)
        damage = next(e for e in reversed(game.view(0)['events']) if e.get('impact') == 'torpedo')
        self.assertEqual((damage['target'], damage['amount'], damage['torpedo_section'],
                          damage['torpedo_protection_pct']), (red[carrier].uid, 3, 'ends', 0))
        self.assertEqual(red['reef'].hp, red['reef'].spec.hp)

    def test_hidden_route_does_not_change_legal_lanes_and_launch_position_controls_range(self):
        original, blue, red = battlefield((KITAKAMI,), ('dawn',))
        original.conquest = ConquestGame(random.Random(37))
        original.conquest.layout.update(width_km=40., height_km=40.)
        kit, target = blue[KITAKAMI], red['dawn']
        name = original.conquest.points[0]['name']
        original.conquest.passages[0][kit.uid] = Passage(.1, .5, name, arrived=True)
        original.conquest.passages[1][target.uid] = Passage(.8, .5, name, arrived=True)
        near = deepcopy(original)
        near.conquest.passages[1][target.uid].u = .35
        for table in (original, near):
            table._players[1].board[0].equipment.smoke = 'fuel_smoke'
            self.assertTrue(table.view(0)['players'][1]['board'][0]['hidden'])
        self.assertEqual([a for a in original.view(0)['legal'] if a.get('ability') == 'torpedo'],
                         [a for a in near.view(0)['legal'] if a.get('ability') == 'torpedo'])
        for table, damage in ((original, 0), (near, 2)):
            table.apply(0, shot(kit, 0))
            # Moving the launch ship next to the distant target, or far away from the near one,
            # cannot modify a salvo already at sea.
            table.conquest.passages[0][kit.uid].u = .9
            end_before_impact(table, 1)
            next_side(table)
            victim = table._players[1].board[0]
            self.assertEqual(victim.hp, victim.spec.hp-damage)

    def test_belt_and_spread_are_applied_before_rounding_to_card_damage(self):
        somers, midway = 'ship_3760076784', 'ship_4179605488'
        game, blue, red = battlefield((somers,), ('tide', 'reef', midway))
        game.apply(0, shot(blue[somers], 1, 2))
        end_before_impact(game, 1)
        next_side(game)
        # 17,900 / 7,000 × .75 spread × .75 protection = 1.44. Rounding the two-lane
        # forecast to 2 before applying the belt would incorrectly round the final hit up to 2.
        hit = next(e for e in game.view(1)['events'] if e.get('wave_id') and e.get('target') == red[midway].uid)
        self.assertEqual((hit['amount'], hit['raw_torpedo_damage'], hit['torpedo_protection_pct']), (1, 17900, 25))

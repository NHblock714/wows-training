import unittest

from test_duel_equipment import ability, battlefield, next_side
from test_duel_shells import strike


def preview(game, seat, attacker, target, shell='AP'):
    return game.view(seat)['attack_previews'][attacker.uid][target.uid]['shells'][shell]


def take_trap(player, key):
    trap = next(card for card in player.deck + player.hand if card.spec.key == key)
    (player.deck if trap in player.deck else player.hand).remove(trap)
    player.trap = trap


class DuelTacticalTests(unittest.TestCase):
    def test_native_range_controls_target_list_counterfire_and_preview(self):
        game, blue, red = battlefield(('dawn',), ('foam',))
        yamato, harugumo = blue['dawn'], red['foam']
        harugumo.lane = 3
        detail = preview(game, 0, yamato, harugumo)
        self.assertEqual((detail['distance_km'], detail['can_counter'], detail['retaliation']), (20, False, 0))
        self.assertEqual((yamato.view()['combat_profile']['gun_reload_s'],
                          yamato.view()['combat_profile']['gun_reload_turns']), (30, 2))
        game.apply(0, strike(yamato, 'flagship', 'AP'))
        self.assertEqual(yamato.view()['combat_profile']['gun_cooldown_turns'], 2)
        next_side(game)
        self.assertEqual(yamato.equipment.reloading, 1)
        rejected = strike(harugumo, yamato, 'AP')
        self.assertNotIn(rejected, game.legal_actions(1))
        with self.assertRaises(ValueError):
            game.apply(1, rejected)
        self.assertNotIn(yamato.uid, game.view(1)['attack_previews'][harugumo.uid])
        game.apply(1, dict(type='reposition', card=harugumo.uid, lane=1))
        self.assertIn(rejected, game.legal_actions(1))

    def test_torpedo_range_and_native_reload_continue_on_withdrawal(self):
        game, blue, _ = battlefield(('foam',), ())
        ship = blue['foam']
        def torpedo():
            return next(gear for gear in ship.view()['abilities'] if gear['key'] == 'torpedo')
        stats = torpedo()
        self.assertEqual((stats['range_km'], stats['reload_turns']), (12, 9))
        self.assertGreater(stats['reload_seconds'], 150)
        def shoot(lane):
            return dict(type='ability', card=ship.uid, ability='torpedo', lanes=[lane])
        self.assertNotIn(shoot(2), game.legal_actions(0))
        game.apply(0, shoot(1))
        for remaining in (8, 7):
            next_side(game)
            self.assertEqual(torpedo()['cooldown'], remaining)
        game.apply(0, dict(type='withdraw', card=ship.uid))
        for remaining in range(6, -1, -1):
            next_side(game)
            self.assertEqual(torpedo()['cooldown'], remaining)
            self.assertNotIn(shoot(1), game.legal_actions(0))
        self.assertTrue(ship.off_board)
        next_side(game)
        game.apply(0, dict(type='play', card=ship.uid))
        self.assertFalse(ship.off_board)
        self.assertIn(shoot(1), game.legal_actions(0))
        game.apply(0, shoot(1))
        self.assertEqual(torpedo()['cooldown'], stats['reload_turns'])

    def test_native_calibration_and_cross_lane_penalties_do_not_stack(self):
        game, blue, red = battlefield(('citadel', 'dawn'), ('reef', 'foam', 'daring'))
        wide, precise, low, agile = blue['citadel'], blue['dawn'], red['foam'], red['daring']
        self.assertEqual((agile.combat_profile['maneuver'], low.combat_profile['maneuver']), ('high', 'low'))
        self.assertEqual((wide.combat_profile['accuracy'], precise.combat_profile['accuracy']), ('wide', 'precise'))
        self.assertEqual((wide.combat_profile['dispersion_15km_m'], precise.combat_profile['dispersion_15km_m']), (210, 192))
        detail = preview(game, 0, wide, agile)
        self.assertEqual((detail['dispersion_penalty'], detail['evasion_penalty'], detail['aim_penalty']), (2, 2, 2))
        self.assertEqual(preview(game, 0, wide, low)['evasion_penalty'], 0)
        self.assertEqual(preview(game, 0, precise, agile)['aim_penalty'], 0)

    def test_slava_precision_is_reserved_for_the_two_lane_gap(self):
        slava = 'ship_3760141776'
        game, blue, red = battlefield((slava,), ('daring',))
        shooter, target = blue[slava], red['daring']
        self.assertEqual(shooter.combat_profile['accuracy_style'], 'long_range')
        for lane, band, accuracy, evasion in ((0, 'near', 'ordinary', 0), (1, 'mid', 'ordinary', 1),
                                             (2, 'far', 'precise', 0)):
            target.lane = lane
            detail = preview(game, 0, shooter, target)
            self.assertEqual((detail['range_band'], detail['accuracy'], detail['evasion_penalty']),
                             (band, accuracy, evasion))
        shooter.lane, target.lane = 2, 0
        self.assertEqual(preview(game, 0, shooter, target)['range_band'], 'far')

    def test_soviet_close_families_counter_paid_evasion_only_at_point_blank(self):
        kremlin = 'ship_4179572176'
        petro = 'ship_3969824208'
        game, blue, red = battlefield(('daring',), ('tide', kremlin))
        target, shooter = blue['daring'], red[kremlin]
        game.apply(0, dict(type='reposition', card=target.uid, lane=1))
        next_side(game)
        self.assertTrue(target.equipment.evading)
        detail = preview(game, 1, shooter, target)
        self.assertEqual((detail['range_band'], detail['accuracy'], detail['aim_penalty']), ('near', 'precise', 0))
        target.lane = 2
        detail = preview(game, 1, shooter, target)
        self.assertEqual((detail['range_band'], detail['accuracy'], detail['evasion_penalty']), ('mid', 'precise', 1))

        game, blue, red = battlefield((petro,), ('foam',))
        target, shooter = red['foam'], blue[petro]
        self.assertEqual(shooter.combat_profile['accuracy_style'], 'close_range')
        target.lane = 2
        detail = preview(game, 0, shooter, target)
        self.assertEqual((detail['range_band'], detail['accuracy']), ('far', 'wide'))
        self.assertGreater(detail['dispersion_penalty'], 0)
        self.assertEqual(detail['evasion_penalty'], 0)

    def test_soviet_heavy_cruisers_without_the_native_curve_keep_balanced_precision(self):
        independent = ('ship_4179539408', 'ship_3760109008', 'ship_3749623504')  # Moskva, Stalingrad, Yoshino
        game, blue, red = battlefield(independent, ('foam',))
        target = red['foam']
        target.lane = 2
        for shooter in blue.values():
            self.assertEqual(shooter.combat_profile['accuracy_style'], 'balanced')
            self.assertEqual(preview(game, 0, shooter, target)['accuracy'], shooter.combat_profile['accuracy'])

    def test_paid_high_maneuver_evasion_and_radar_lock_end_on_the_right_turn(self):
        for radar in (False, True):
            with self.subTest(radar=radar):
                game, blue, red = battlefield(('daring',), ('tide', 'reef'))
                target, shooter = blue['daring'], red['reef']
                target.hp = shooter.hp = 12  # Exercise evasion expiry after a nonlethal exchange.
                game.apply(0, dict(type='reposition', card=target.uid, lane=1))
                self.assertTrue(target.equipment.evading)
                game.apply(0, dict(type='end', prepare=target.uid))
                detail = preview(game, 1, shooter, target)
                self.assertEqual((detail['dispersion_penalty'], detail['evasion_penalty'], detail['aim_penalty']), (0, 2, 2))
                if radar:
                    ability(game, shooter, 'radar')
                    self.assertFalse(target.equipment.initiative_prepared)
                    self.assertTrue(target.equipment.radar_locked)
                    self.assertEqual(preview(game, 1, shooter, target)['aim_penalty'], 0)
                game.apply(1, strike(shooter, target, 'AP'))
                self.assertFalse(target.equipment.evading)
                next_side(game)
                self.assertEqual(target.equipment.radar_locked, bool(shooter.equipment.sensor_ticks.get('radar')))

    def test_initiative_is_public_and_resolves_after_the_defenders_trap(self):
        for trap in (False, True):
            with self.subTest(trap=trap):
                game, blue, red = battlefield(('tide',), ('dusk',))
                attacker, target = blue['tide'], red['dusk']
                attacker.hp, target.hp = 2, 3
                target.lane = 1
                prepare = dict(type='end', prepare=attacker.uid)
                self.assertIn(prepare, game.legal_actions(0))
                with self.assertRaises(ValueError):
                    game.apply(0, dict(prepare, guard=attacker.uid))
                game.apply(0, prepare)
                if trap:
                    take_trap(game._players[1], 'smoke')
                next_side(game)
                self.assertTrue(attacker.equipment.initiative_prepared)
                detail = preview(game, 0, attacker, target)
                self.assertEqual((detail['initiative'], detail['canceled_shot']), ('attacker', 'defender'))
                game.apply(0, strike(attacker, target, 'AP'))
                if trap:
                    self.assertEqual((game.phase, game.actor, game.active), ('reaction', 1, 0))
                    self.assertEqual(game.view(1)['pending']['initiative'], 'attacker')
                    game.apply(1, dict(type='react'))
                    self.assertEqual((attacker.hp, target.hp), (0, 2))
                else:
                    self.assertEqual((attacker.hp, target.hp), (2, 0))
                self.assertFalse(attacker.equipment.initiative_prepared)

    def test_defender_initiative_blocks_lethal_shot_but_a_tie_stays_simultaneous(self):
        for both in (False, True):
            with self.subTest(both=both):
                game, blue, red = battlefield(('tide',), ('dusk',))
                target, shooter = blue['tide'], red['dusk']
                target.hp, shooter.hp = 2, 3
                shooter.lane = 1
                game.apply(0, dict(type='end', prepare=target.uid))
                if both:
                    # Allow the other side's prior order to be visible in this exact exchange.
                    game.apply(1, dict(type='end', prepare=shooter.uid))
                    self.assertEqual(preview(game, 0, target, shooter)['initiative'], 'simultaneous')
                    game.apply(0, strike(target, shooter, 'AP'))
                    self.assertEqual((target.hp, shooter.hp), (0, 0))
                else:
                    detail = preview(game, 1, shooter, target)
                    self.assertEqual((detail['initiative'], detail['canceled_shot']), ('defender', 'attacker'))
                    game.apply(1, strike(shooter, target, 'AP'))
                    self.assertEqual((target.hp, shooter.hp), (2, 0))
                    events = game.view(1)['events']
                    self.assertEqual(next(event for event in events if event['type'] == 'attack')['initiative'], 'defender')
                    self.assertEqual(next(event for event in events if event['type'] == 'initiative')['order'], 'defender')

    def test_preparation_expires_at_owners_next_end(self):
        game, blue, red = battlefield(('tide',), ('dusk',))
        prepared = blue['tide']
        game.apply(0, dict(type='end', prepare=prepared.uid))
        next_side(game)
        self.assertTrue(prepared.equipment.initiative_prepared)
        next_side(game)
        self.assertEqual(preview(game, 1, red['dusk'], prepared)['initiative'], 'simultaneous')

    def test_rapid_gun_repeats_only_at_same_target_and_lanes_next_own_turn(self):
        for move in (False, True):
            with self.subTest(move=move):
                game, blue, red = battlefield(('foam',), ('dusk',))
                shooter, target = blue['foam'], red['dusk']
                target.hp = 12  # Keep the same target alive across successive salvos.
                target.lane = 1
                self.assertEqual((shooter.combat_profile['reload'], shooter.combat_profile['reload_s']), ('rapid', 3))
                self.assertEqual(preview(game, 0, shooter, target)['sustained_bonus'], 0)
                game.apply(0, strike(shooter, target, 'AP'))
                # Simulate a same-turn readying effect to verify it cannot double the benefit.
                shooter.ready = True
                shooter.equipment.reloading = 0
                self.assertEqual(preview(game, 0, shooter, target)['sustained_bonus'], 0)
                next_side(game)
                next_side(game)
                if move:
                    game.apply(0, dict(type='reposition', card=shooter.uid, lane=2))
                detail = preview(game, 0, shooter, target)
                self.assertEqual((detail['sustained_bonus'], detail['damage']), (int(not move), shooter.salvo_power + int(not move)))
                game.apply(0, strike(shooter, target, 'AP'))
                self.assertEqual(target.hp, detail['target_hp'])

    def test_forty_second_gun_needs_two_clock_steps_and_cannot_counter_half_loaded(self):
        game, blue, red = battlefield(('solstice',), ('tide',))
        shooter, opponent = blue['solstice'], red['tide']
        self.assertEqual((shooter.combat_profile['reload'], shooter.combat_profile['reload_s']), ('slow', 40))
        game.apply(0, strike(shooter, 'flagship', 'AP'))
        next_side(game)
        self.assertEqual(preview(game, 1, opponent, shooter)['retaliation'], 0)
        game.apply(1, strike(opponent, shooter, 'AP'))
        next_side(game)
        attack = strike(shooter, 'flagship', 'AP')
        self.assertIn(attack, game.legal_actions(0))

    def test_fast_engine_boost_permits_one_free_move_without_command(self):
        for ship, fast in (('wake', True), ('cape', False)):
            with self.subTest(ship=ship):
                game, blue, _ = battlefield((ship,), ('dusk',))
                mover = blue[ship]
                mover.ready = False
                game._players[0].energy = 1
                ability(game, mover, 'engine_boost')
                move = dict(type='reposition', card=mover.uid, lane=2)
                self.assertEqual(move in game.legal_actions(0), fast)
                self.assertEqual(mover.equipment.free_reposition, fast)
                if fast:
                    game.apply(0, move)
                    self.assertEqual(game._players[0].energy, 0)
                    self.assertEqual(game.view(0)['events'][-1]['cost'], 0)
                    self.assertFalse(any(a['type'] == 'reposition' for a in game.legal_actions(0)))

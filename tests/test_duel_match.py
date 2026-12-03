"""Match setup, unique rosters, and continuing off-board ship state."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from wows_training.desktop.duel_turn_clock import DuelTurnClock
from wows_training.duel_engine import CATALOG, TRAINING_SHIPS, DuelGame, _Card, starter_deck
from wows_training.duel_match import DEFAULT_MATCH, command_limits, command_power_band, match_config
from wows_training.duel_torpedoes import deploy, occupied_lanes


def settle_mulligan(game):
    while game.phase == 'mulligan':
        game.apply(game.actor, {'type': 'mulligan', 'cards': []})


class DuelMatchTests(unittest.TestCase):
    def test_class_limits_validate_only_the_deployed_prefix_and_are_immutable(self):
        limits = {'DD': 3, 'CV': 0}
        config = match_config({'ship_count': 6, 'class_limits': limits})
        limits['DD'] = 0
        config.as_dict()['class_limits']['DD'] = 1
        self.assertEqual(config.class_limits, {'DD': 3, 'CV': 0})
        self.assertEqual(match_config(config.as_dict()), config)
        self.assertEqual([c.key for c in starter_deck(lineup=TRAINING_SHIPS, config=config) if c.kind=='ship'],
                         list(TRAINING_SHIPS[:6]))
        with self.assertRaisesRegex(ValueError, '驱逐舰'):
            starter_deck(lineup=TRAINING_SHIPS, config=match_config({'ship_count': 7, 'class_limits': {'DD': 3}}))
        for raw in (None, [], {'CL': 2}, {'BB': True}, {'SS': -1}, {'CV': 13},
                    {'SS': '0'}, dict(DD=1,CA=1,BB=1,CV=1,SS=1)):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                match_config({'class_limits': raw})

    def test_twelve_ships_are_accepted_including_a_twelve_ship_class_limit(self):
        for count in (11, 12):
            config = match_config({'ship_count': count, 'class_limits': {'DD': 12, 'CV': 0}})
            ships = [c.key for c in starter_deck(config=config) if c.kind == 'ship']
            self.assertEqual(ships, list(TRAINING_SHIPS[:count]))
        with self.assertRaisesRegex(ValueError, '舰船种数'):
            match_config({'ship_count': 13})

    def test_command_power_thresholds_are_inclusive_bounded_and_preview_matches_the_table(self):
        cases = ((None, 0, (8, 12)), (0, 0, (8, 12)), (39_999, 0, (8, 12)),
                 (40_000, 40_000, (9, 12)), (89_999, 40_000, (9, 12)),
                 (90_000, 90_000, (9, 13)), (8_000_000, 90_000, (9, 13)))
        for power, band, limits in cases:
            with self.subTest(power=power):
                self.assertEqual(command_power_band(power), band)
                self.assertEqual(command_limits(power), limits)
                game = DuelGame(seed=4, battle_mode='conquest', account_powers=(None, band))
                for viewer in (0, 1, None):
                    player = game.view(viewer)['players'][1]
                    self.assertEqual((player['opening_command'], player['command_cap']), limits)
        for powers in (False, [], [90_000], [None, -1], ['90000', 0], [None, True], [40_000.5, None]):
            with self.subTest(powers=powers), self.assertRaises(ValueError):
                DuelGame(account_powers=powers)

    def test_account_command_applies_only_at_opening_and_after_base_ceiling_for_each_seat(self):
        for mode, base, boosted in (
                ('classic', (2, 3, 4, 5, 6, 7, 7, 7), (3, 3, 4, 5, 6, 7, 8, 8)),
                ('conquest', (8, 10, 11, 12, 12, 12), (9, 10, 11, 12, 13, 13))):
            with self.subTest(mode=mode):
                game = DuelGame(seed=4, first=1, battle_mode=mode, account_powers=(0, 90_000))
                settle_mulligan(game)
                for low, high in zip(base, boosted):
                    for seat, expected in ((1, high), (0, low)):
                        view = game.view(seat)
                        self.assertEqual(view['actor'], seat)
                        own = view['players'][seat]
                        self.assertEqual((own['energy'], own['max_energy'], own['reserve']), (expected, expected, 0))
                        self.assertEqual(view['command_cap'], (boosted if seat else base)[-1])
                        game.apply(seat, {'type': 'end'})
                        self.assertEqual(game.view(1-seat)['players'][seat]['reserve'], 1)

    def test_flagship_disruption_reduces_actual_command_and_series_keeps_account_with_its_owner(self):
        game = DuelGame(seed=12, battle_mode='conquest', config={'best_of': 3}, account_powers=(90_000, None))
        settle_mulligan(game)
        for _ in range(7):
            game.apply(game.actor, {'type': 'end'})
        game._players[0].command_disruption_turns = 2
        game.apply(1, {'type': 'end'})
        own = game.view(0)['players'][0]
        self.assertEqual((own['energy'], own['max_energy'], own['command_cap'], own['command_penalty']), (11, 11, 13, 2))
        game.conquest.remaining_seconds = 0
        game.conquest.score = [450, 425]
        game._finish_check()
        for seat in (0, 1):
            game.apply(seat, {'type': 'series_ready', 'round': 1})
        settle_mulligan(game)
        self.assertEqual((game.actor, game.view(1)['players'][1]['energy']), (1, 8))
        game.apply(1, {'type': 'end'})
        self.assertEqual(game.view(0)['players'][0]['energy'], 9)

    def test_series_tallies_draws_once_and_rebuilds_full_decks_with_alternating_starter(self):
        for best_of, outcomes in ((1, ('draw',)), (3, (1, 'draw', 0, 1)), (5, (0, 0, 0))):
            game = DuelGame(seed=117, first=1, config={'best_of':best_of}, battle_mode='conquest')
            wins = [0, 0]
            for index, outcome in enumerate(outcomes):
                self.assertEqual(game.actor, 1-index%2)
                self.assertEqual(game.series_round, index+1)
                self.assertTrue(all(p.hp == p.max_hp and not p.board and len(p.hand) == 4 for p in game._players))
                self.assertFalse(game.view(1)['players'][0]['hand'])
                settle_mulligan(game)
                game.conquest.remaining_seconds = 0
                game.conquest.score = [450 + (outcome == 0), 450 + (outcome == 1)]
                game._finish_check()
                game._finish_check()
                if outcome != 'draw':
                    wins[outcome] += 1
                self.assertEqual(game.series_wins, wins)
                self.assertEqual(game.winner, outcome)
                self.assertEqual(game.series_finished, index == len(outcomes)-1)
                if game.series_finished:
                    self.assertEqual(game.legal_actions(0), [])
                    self.assertEqual(game.legal_actions(1), [])
                    continue
                confirm = {'type':'series_ready', 'round':index+1}
                revision = game.revision
                game.apply(1, confirm)
                self.assertEqual(game.view(0)['series']['ready'], [1])
                with self.assertRaises(ValueError):
                    game.apply(1, confirm)
                game.apply(0, confirm)
                self.assertEqual((game.revision, game.phase), (revision+2, 'mulligan'))
                with self.assertRaises(ValueError):
                    game.apply(0, confirm)
        for bad in (True, 0, 2, 4, 6, '3'):
            with self.assertRaises(ValueError):
                match_config({'best_of':bad})

    def test_configuration_produces_unique_cards_scaled_health_and_four_lanes(self):
        config = match_config({'ship_count': 8, 'honor_count': 3, 'hp_percent': 175, 'score_target': 1400})
        deck = starter_deck(lineup=TRAINING_SHIPS, config=config)
        ships = [card for card in deck if card.kind == 'ship']
        self.assertEqual((len(deck), len(ships), len({card.ship_id for card in ships})), (21, 8, 8))
        self.assertEqual(next(card.hp for card in ships if card.key == 'dawn'), 12)
        game = DuelGame(seed=55, config=config, battle_mode='conquest')
        view = game.view(0)
        self.assertEqual(view['config'], config.as_dict())
        self.assertEqual(view['board_limit'], 4)
        self.assertEqual([player['max_hp'] for player in view['players']], [32, 32])
        self.assertEqual((view['conquest']['target'], view['conquest']['hull_limit']), (1400, 8))
        self.assertGreaterEqual(sum(card['kind'] == 'ship' for card in view['players'][0]['hand']), 2)
        with self.assertRaisesRegex(ValueError, '至少 8'):
            starter_deck(lineup=TRAINING_SHIPS[:6], config=config)
        with self.assertRaises(ValueError):
            match_config({'honor_count': True})

    def test_fourth_slot_and_recalled_card_cooldowns_tick_without_new_charges(self):
        game = DuelGame(seed=55, config=DEFAULT_MATCH, battle_mode='conquest')
        settle_mulligan(game)
        p = game._players[0]
        p.energy = 7
        for key in ('foam', 'tide', 'reef', 'dawn'):
            hull = _Card(key, CATALOG[key], hp=3)
            deploy(p, hull)
        self.assertEqual([card.uid for card in occupied_lanes(p.board)], ['foam', 'tide', 'reef', 'dawn'])
        hull = p.board[3]
        hull.equipment.charges['repair_party'] = 1
        hull.equipment.cooldowns['repair_party'] = 2
        hull.equipment.slow_reload = 2
        game.apply(0, {'type': 'withdraw', 'card': hull.uid})
        self.assertEqual(p.energy, 6)
        self.assertEqual((hull.hp, hull.equipment.charges['repair_party']), (3, 1))
        self.assertNotIn(hull, p.board)
        self.assertIs(p.hand[-1], hull)
        self.assertTrue(hull.off_board)
        actions = game.legal_actions(0)
        self.assertFalse(any('contest' in action or action['type'] == 'withdraw' for action in actions))
        self.assertNotIn({'type': 'play', 'card': hull.uid}, actions)
        self.assertFalse(game.view(1)['players'][0]['hand'])
        game.apply(0, {'type': 'end'})
        game.apply(1, {'type': 'end'})
        self.assertEqual((hull.equipment.cooldowns['repair_party'], hull.equipment.slow_reload), (1, 1))
        self.assertEqual(hull.equipment.charges['repair_party'], 1)
        self.assertEqual(hull.hp, 3)
        p.energy = 7
        game.apply(0, {'type': 'play', 'card': hull.uid})
        self.assertIs(occupied_lanes(p.board)[3], hull)
        self.assertFalse(hull.off_board)
        self.assertFalse(hull.ready)

    def test_clock_preserves_turn_budget_during_reaction_and_pauses(self):
        app = QApplication.instance() or QApplication([])
        game = DuelGame(seed=55, config={'turn_seconds': 30})
        settle_mulligan(game)
        expired = []
        parent = QObject()
        clock = DuelTurnClock(expired.append, parent)
        clock.sync(game)
        clock._timer.start(1000)
        game.phase = 'reaction'
        clock.sync(game)
        self.assertGreater(clock.annotate(game.view(0))['turn_remaining_ms'], 19_000)
        clock.pause()
        self.assertIsNone(clock.annotate(game.view(0))['turn_remaining_ms'])
        game.phase = 'main'
        clock.sync(game)
        self.assertLessEqual(clock.annotate(game.view(0))['turn_remaining_ms'], 1000)
        clock._timer.start(1)
        for _ in range(10):
            if expired:
                break
            QTest.qWait(10)
        self.assertEqual(expired, [game])
        self.assertEqual(game.timeout_action(), {'type': 'end'})
        clock.sync(None)
        self.assertIsNotNone(app)

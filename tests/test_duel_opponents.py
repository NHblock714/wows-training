import unittest
from collections import Counter
from copy import deepcopy

from test_duel_engine import card_to
from test_duel_equipment import battlefield
from wows_training.duel_engine import CATALOG, DuelGame, choose_bot_action, starter_deck
from wows_training.duel_match import MAX_SHIP_COUNT, match_config
from wows_training.duel_opponents import DIFFICULTIES, exercise_ships


class DuelOpponentTests(unittest.TestCase):
    def test_exercise_rosters_scale_with_slots_and_leave_player_unlocks_alone(self):
        six_grades = {'cadet': '白白白绿白白', 'standard': '绿蓝蓝绿紫蓝', 'veteran': '紫蓝蓝蓝紫金'}
        merit_grades = {'cadet': '白白绿绿', 'standard': '蓝蓝蓝紫', 'veteran': '金红紫金'}
        for hull_count in range(6, MAX_SHIP_COUNT + 1):
            for honor_count in range(5):
                config = match_config(dict(ship_count=hull_count, honor_count=honor_count))
                plans = {}
                for level in DIFFICULTIES:
                    with self.subTest(level=level, ships=hull_count, honors=honor_count):
                        game = DuelGame(seed=57, first=1, config=config, solo_difficulty=level,
                                        achievements=((), None))
                        player, opponent = game._round_decks
                        self.assertEqual(list(player), starter_deck(achievements=(), config=config))
                        self.assertFalse(any(c.kind == 'achievement' for c in player))
                        self.assertEqual(len(opponent), len(player))
                        ships = [c for c in opponent if c.kind == 'ship']
                        honors = [c for c in opponent if c.kind == 'achievement']
                        support = [c for c in opponent if c.kind in ('order', 'reaction')]
                        self.assertEqual(len({c.ship_id for c in ships}), hull_count)
                        self.assertEqual(''.join(c.rarity for c in ships[:6]), six_grades[level])
                        self.assertEqual(''.join(c.rarity for c in honors), merit_grades[level][:honor_count])
                        self.assertTrue(all(c == CATALOG[c.key] for c in honors + support))
                        self.assertEqual(len(support), 10)
                        self.assertEqual(set(c.kind for c in support), {'order', 'reaction'})
                        self.assertTrue(all(c.rarity == '白' for c in support))
                        self.assertEqual(game.bot_action(), choose_bot_action(game.view(1), level))
                        plans[level] = tuple(sorted(Counter(c.key for c in support).items()))
                self.assertEqual(len(set(plans.values())), 3)

    def test_every_difficulty_can_field_a_full_fleet_of_one_class_with_the_grade_curve(self):
        classes = ('DD','CA','BB','CV','SS')
        for level in DIFFICULTIES:
            baseline = starter_deck(config=match_config({'ship_count':MAX_SHIP_COUNT}), exercise_difficulty=level)
            grades = [ship.rarity for ship in baseline if ship.kind=='ship']
            for cls in classes:
                with self.subTest(level=level, only=cls):
                    config = match_config({'ship_count':MAX_SHIP_COUNT, 'class_limits': {c:0 for c in classes if c != cls}})
                    fleet = [c for c in starter_deck(config=config,exercise_difficulty=level) if c.kind=='ship']
                    self.assertEqual(len({c.ship_id for c in fleet}), MAX_SHIP_COUNT)
                    self.assertEqual([c.ship_class for c in fleet], [cls]*MAX_SHIP_COUNT)
                    self.assertEqual([c.rarity for c in fleet], grades)

    def test_incomplete_catalog_reports_available_unique_hulls(self):
        cfg = match_config({'class_limits':dict(DD=6,CA=0,BB=0,CV=0,SS=0)})
        small = {k:CATALOG[k] for k in ('tide','dusk','reef')}
        small['same_id'] = small['tide']
        with self.assertRaisesRegex(ValueError, '2 艘，需要 6 艘'):
            exercise_ships('standard', cfg, small)

    def test_cadet_can_play_a_merit_and_counts_it_against_the_turn_budget(self):
        game = DuelGame(seed=75, first=1, solo_difficulty='cadet')
        for _ in range(2):
            game.apply(game.actor, dict(type='mulligan', cards=[]))
        player = game._players[1]
        player.deck.extend(player.hand)
        player.hand.clear()
        merit = card_to(game, 1, 'achievement_account_age_2')
        self.assertEqual(game.bot_action(), dict(type='play', card=merit.uid))
        game.apply(1, game.bot_action())
        card_to(game, 1, 'pursuit')
        self.assertNotEqual(game.bot_action().get('card'), player.hand[-1].uid)

    def test_standard_remains_the_neutral_simulator_policy_and_all_policies_use_seat_actions(self):
        for level in ('cadet','standard','veteran'):
            game = DuelGame(seed=242, first=0, battle_mode='conquest')
            deployed = offensive = 0
            while game.phase!='finished':
                self.assertLess(len(game.history),1500)
                seat = game.actor
                view = game.view(seat)
                action = choose_bot_action(view,level)
                self.assertIn(action,view['legal'])
                if level=='standard':
                    self.assertEqual(action,game.bot_action())
                if level=='cadet' and view['phase']=='main':
                    if action['type']=='play':
                        card=next(c for c in view['players'][seat]['hand'] if c['uid']==action['card'])
                        deployed += card['kind']=='ship'
                        offensive += card['kind']!='ship'
                    offensive += action['type'] in ('attack','ability')
                    self.assertLessEqual(deployed,1)
                    self.assertLessEqual(offensive,1)
                    if action['type']=='end':
                        deployed=offensive=0
                game.apply(seat,action)
            with self.assertRaises(ValueError):
                choose_bot_action(view,'unrecognised')

    def test_veteran_saves_last_command_for_covered_reaction(self):
        game, blue, _ = battlefield(('reef',), ('dusk',))
        player = game._players[0]
        player.trap = card_to(game,0,'smoke')
        player.hand.clear()
        player.energy, player.withdraw_open, player.repositioned = 1, False, True
        scout = blue['reef']
        scout.ready = False
        for key in scout.equipment.charges:
            if key!='hydro':
                scout.equipment.cooldowns[key]=1
        self.assertEqual(game.bot_action('standard').get('ability'),'hydro')
        self.assertEqual(game.bot_action('veteran')['type'],'end')

    def test_veteran_moves_a_fragile_ship_off_a_public_incoming_track(self):
        game, blue, _ = battlefield(('reef',), ('dusk',))
        blue['reef'].hp=2
        view=game.view(0)
        view['torpedo_waves']=[dict(target_seat=0,eta=1,lanes=[0])]
        action=choose_bot_action(view,'veteran')
        self.assertEqual((action['type'],action['card']),('reposition',blue['reef'].uid))
        self.assertNotEqual(action['lane'],0)

    def test_all_difficulties_make_the_same_choice_against_unrevealed_alternate_torpedo_spreads(self):
        one, blue, _ = battlefield(('dusk',), ('meridian',))
        two = deepcopy(one)
        for table, lanes in ((one,[0]),(two,[1,2])):
            table.apply(0,dict(type='ability',card=blue['dusk'].uid,ability='torpedo',lanes=lanes))
            table.apply(0,dict(type='end'))
        self.assertEqual(one.view(1),two.view(1))
        self.assertNotEqual(one.view(0)['torpedo_waves'],two.view(0)['torpedo_waves'])
        for level in ('cadet','standard','veteran'):
            self.assertEqual(one.bot_action(level), two.bot_action(level))

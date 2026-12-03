import unittest

from wows_training.duel_lesson import GuidedExercise


def advance_to(lesson, step, point='A', shell='HE'):
    for _ in range(50):
        if lesson.step == step:
            return
        view = lesson.view()
        if view['lesson']['reading']:
            lesson.read(lesson.step)
        else:
            choices = view['legal']
            choice = next((a for a in choices if a.get('point') == point or a.get('shell') == shell), choices[0])
            lesson.apply(choice)
    raise AssertionError(f'教学停在 {lesson.step}，未到达 {step}')


class GuidedExerciseTests(unittest.TestCase):
    def test_each_taught_paid_maneuver_can_launch_and_return_to_harbor(self):
        for point in 'AC':
            sample=GuidedExercise()
            advance_to(sample,'maneuver',point)
            for choice in sample.view()['legal']:
                with self.subTest(point=point,lane=choice['lane']):
                    lesson=GuidedExercise()
                    advance_to(lesson,'maneuver',point)
                    before=lesson.game._players[0].energy
                    lesson.apply(dict(type='reposition',card=lesson.scout.uid,lane=choice['lane']))
                    self.assertEqual(lesson.game._players[0].energy,before-1)
                    self.assertTrue(lesson.scout.equipment.evading)
                    self.assertEqual(lesson.step,'torpedo')
                    advance_to(lesson,'harbor_ready',point)
                    self.assertEqual(lesson.scout.sector,'home')
                    self.assertIn(lesson.scout,lesson.game._players[0].board)
                    self.assertNotIn(lesson.scout.uid, lesson.game.conquest.passages[0])

    def test_each_opening_route_and_shell_reaches_a_real_response(self):
        sample = GuidedExercise()
        advance_to(sample, 'shoot')
        shells = [a['shell'] for a in sample.view()['legal']]
        advance_to(sample, 'dispatch')
        points = [a['point'] for a in sample.view()['legal']]
        self.assertGreater(len(shells), 1)
        self.assertGreater(len(points), 1)
        for point in points:
            for shell in shells:
                with self.subTest(point=point, shell=shell):
                    lesson = GuidedExercise()
                    advance_to(lesson, 'set_trap', point, shell)
                    self.assertGreater(lesson.damage, 0)
                    self.assertEqual(lesson.view()['legal'], [dict(type='set', card=lesson.trap.uid)])
                    lesson.apply(lesson.view()['legal'][0])
                    self.assertEqual(lesson.game.view(1)['players'][0]['trap'], {'hidden': True})
                    lesson.apply(dict(type='end'))
                    view = lesson.view()
                    self.assertEqual((lesson.step, view['phase'], view['actor']), ('react', 'reaction', 0))
                    self.assertEqual(view['pending']['target'], lesson.cruiser.uid)
                    self.assertFalse(lesson.can_bot_act)
                    self.assertCountEqual(view['legal'], [dict(type='react'), dict(type='pass')])
                    respond = shell == shells[0]
                    lesson.apply(dict(type='react' if respond else 'pass'))
                    self.assertEqual(lesson.step, 'scout')
                    self.assertEqual(lesson.view()['players'][0]['trap'] is None, respond)
                    advance_to(lesson, 'torpedo', point, shell)
                    view = lesson.view()
                    self.assertEqual(lesson.game.conquest.sites[point]['owner'], 0)
                    self.assertIsNone(view['winner'])
                    self.assertNotEqual(view['phase'], 'finished')
                    self.assertGreater(lesson.damage, 0)
                    self.assertGreater(len(view['legal']), 1)
                    self.assertTrue(all(a['ability'] == 'torpedo' and a['card'] == lesson.scout.uid for a in view['legal']))
                    # Both narrow and wide launch patterns must work; no hit is required to advance.
                    launch = (max if shell == shells[0] else min)(view['legal'], key=lambda a: len(a['lanes']))
                    energy = view['players'][0]['energy']
                    lesson.apply(launch)
                    view = lesson.view()
                    self.assertEqual(view['lesson']['step'], 'reload')
                    self.assertLess(view['players'][0]['energy'], energy)
                    self.assertEqual(view['torpedo_waves'][0]['lanes'], launch['lanes'])
                    self.assertGreater(lesson.scout.equipment.cooldowns['torpedo'], 0)
                    lesson.read('reload')
                    self.assertEqual(lesson.view()['legal'], [dict(type='end', contest=lesson.scout.uid, point='home')])
                    previous_reload = lesson.scout.equipment.cooldowns['torpedo']
                    advance_to(lesson, 'harbor_ready')
                    self.assertLess(lesson.scout.equipment.cooldowns['torpedo'], previous_reload)
                    self.assertNotIn(lesson.scout,lesson.game._players[0].hand)
                    opponent=lesson.game.view(1)['players'][0]['board']
                    self.assertNotIn(lesson.scout.uid, [ship.get('uid') for ship in opponent])
                    self.assertTrue(any(ship.get('hidden') for ship in opponent))
                    self.assertTrue(any(a.get('card')==lesson.scout.uid and a.get('ability')=='smoke'
                                        for a in lesson.game.legal_actions(0)))

    def test_restarts_are_independent_and_readings_cannot_skip_or_consume_actions(self):
        first, second = GuidedExercise(), GuidedExercise()
        second_view = second.view()
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.view()['legal'], [])
        for invalid in ('complete', 'battle', 'reserve'):
            with self.assertRaises(ValueError):
                first.read(invalid)
        with self.assertRaises(ValueError):
            first.apply(dict(type='end'))
        with self.assertRaises(ValueError):
            first.play_bot_turn()
        advance_to(first, 'radar')
        self.assertNotIn('target', first.view()['lesson'])
        advance_to(first, 'shoot')
        self.assertEqual(first.view()['lesson']['target'], first.target.uid)
        advance_to(first, 'torpedo', point='C')
        revision = first.game.revision
        with self.assertRaises(ValueError):
            first.apply(dict(type='ability', card=first.scout.uid, ability='torpedo', lanes=[42]))
        self.assertEqual((first.step, first.game.revision), ('torpedo', revision))
        self.assertEqual(second.view(), second_view)

    def test_free_battle_preserves_legality_and_only_finishes_on_a_real_win_or_loss(self):
        for play_to_win in (True, False):
            with self.subTest(play_to_win=play_to_win):
                lesson = GuidedExercise()
                advance_to(lesson, 'battle')
                game = lesson.game
                start = len(game.history)
                shared_shots = []
                for _ in range(300):
                    if game.phase == 'finished':
                        break
                    self.assertEqual(lesson.step, 'battle')
                    view = lesson.view()
                    self.assertEqual(view['legal'], game.legal_actions(0))
                    self.assertEqual(view['command_shortfalls'], game.view(0)['command_shortfalls'])
                    if lesson.can_bot_act:
                        expected = game.bot_action('cadet')
                        coach = game.view(1)
                        legal_shots = [a for a in coach['legal'] if a['type']=='attack']
                        if expected['type']=='attack':
                            self.assertIn(expected, legal_shots)
                            if expected['target'] != 'flagship':
                                target = expected['target']
                                self.assertIn(target, [s.get('uid') for s in coach['players'][0]['board']])
                                if coach['attack_previews'][expected['card']][target]['shared_spot']:
                                    shared_shots.append(target)
                        elif expected['type']=='end' and legal_shots:
                            # Cadet may hold fire after its one offensive action for this turn.
                            this_turn = []
                            for event in reversed(coach['events']):
                                if event['type']=='turn':
                                    break
                                if event['seat']==1:
                                    this_turn.append(event['type'])
                            self.assertTrue(set(this_turn).intersection(('attack','order','ability','torpedo_launch')))
                        lesson.play_bot_turn()
                        self.assertEqual(game.history[-1], (1, expected))
                    else:
                        self.assertEqual(game.actor, 0)
                        action = game.bot_action('standard') if play_to_win else next(
                            a for a in view['legal'] if a['type'] in ('end', 'pass'))
                        lesson.apply(action)
                view = lesson.view()
                self.assertEqual((lesson.step, view['phase']), ('complete', 'finished'))
                self.assertEqual(view['winner'], 0 if play_to_win else 1)
                self.assertEqual((view['winner'], view['victory_reason']), game.conquest.outcome())
                self.assertTrue(view['series']['complete'])
                self.assertEqual(view['legal'], [])
                self.assertFalse(lesson.can_bot_act)
                opponent_actions = [a for seat, a in game.history[start:] if seat == 1]
                self.assertTrue(any(a['type'] == 'play' for a in opponent_actions))
                self.assertTrue(any('contest' in a for a in opponent_actions))
                if not play_to_win:
                    self.assertTrue(shared_shots, '陪练须抓住友舰提供的射击窗口')
                for action in (dict(type='end'), dict(type='series_ready', round=1)):
                    with self.assertRaises(ValueError):
                        lesson.apply(action)
                with self.assertRaises(ValueError):
                    lesson.read('complete')

    def test_draw_from_engine_projects_the_same_final_state(self):
        lesson = GuidedExercise()
        # With both fleets standing down, the real conquest clock expires at equal scores.
        game = lesson.game
        while game.phase != 'finished':
            self.assertNotEqual(lesson.step, 'complete')
            game.apply(game.actor, dict(type='end'))
        view = lesson.view()
        self.assertEqual(view['conquest']['remaining_seconds'], 0)
        self.assertEqual((view['winner'], view['victory_reason']), game.conquest.outcome())
        self.assertEqual((lesson.step, view['winner'], view['legal']), ('complete', 'draw', []))
        self.assertFalse(lesson.can_bot_act)

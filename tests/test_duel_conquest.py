import random
from types import SimpleNamespace
import unittest

from wows_training.duel_conquest import MATCH_TIME_SECONDS, TURN_TIME_SECONDS, ConquestGame, conquest_pool
from wows_training.duel_engine import DuelGame


def unit(uid, hull='DD', speed=40, detect=6):
    return SimpleNamespace(uid=uid, hp=7, attacked=False, contest_bonus=False, spec=SimpleNamespace(name=uid, ship_class=hull),
                           equipment=SimpleNamespace(hidden=False, submerged=False, sprinted=False, sensor_ticks={}),
                           combat_profile={'speed_knots':speed, 'detect_km':detect})


def chart():
    op = ConquestGame(random.Random(1))
    op.layout.update(width_km=40., height_km=40.)
    op.points[:] = [dict(op.points[0], name=name, u=u, v=.5) for name,u in [('A', .2),('B', .5),('C', .8)]]
    op.sites = {point['name']: point for point in op.points}
    return op


def tick(op, sides, seat, uid=None, point=None, engage=lambda *_: None):
    return op.end_turn(seat, uid, point, sides, 0, engage)


class ConquestTests(unittest.TestCase):
    def test_replay_layout_pairs_are_seeded_and_points_are_registered(self):
        self.assertGreater(len(conquest_pool()), 1)
        layouts = {row['layout_id']: row for rows in conquest_pool().values() for row in rows}
        self.assertTrue(all('制海权' in row['mode'] and len(row['points']) >= 3 for row in layouts.values()))
        self.assertTrue(all(key.rsplit('/',1)[-1] not in {'domination_2point','armsrace','cvc_domination_brawl'}
                            for key in layouts))
        for seed in range(32):
            op = ConquestGame(random.Random(seed))
            v = op.view()
            self.assertEqual(v, ConquestGame(random.Random(seed)).view())
            self.assertEqual(v['map_id'], layouts[v['layout_id']]['map_id'])
            self.assertEqual(v['routes'],[[],[]])
            self.assertEqual((v['remaining_seconds'], v['total_seconds'], v['turn_cost_seconds']), (1200,1200,20))
            for p in v['points']:
                self.assertTrue(0 <= p['u'] <= 1 and 0 <= p['v'] <= 1 and p['radius_u'] > 0)
                self.assertEqual(p['yield_points'], (TURN_TIME_SECONDS // p['interval_seconds']) * p['points_per_tick'])

    def test_sealed_orders_visibility_speed_and_station_persistence(self):
        op = chart()
        fast, slow = unit('fast'), unit('slow','BB',24,15)
        sides = [SimpleNamespace(board=[fast]), SimpleNamespace(board=[slow])]
        self.assertEqual(op.destinations(0,fast)['C'],2)
        self.assertEqual(op.destinations(1,slow)['C'],4)
        old = op.view(1,sides)
        tick(op,sides,0,'fast','A')
        self.assertEqual(op.view(0,sides)['pending_order']['point'],'A')
        self.assertIsNone(op.view(1,sides)['pending_order'])
        self.assertEqual(op.view(1,sides)['routes'],old['routes'])
        tick(op,sides,1,'slow','B')
        self.assertEqual(op.view(1,sides)['routes'][0],[])
        tick(op,sides,0)
        tick(op,sides,1)
        self.assertTrue(op.passages[0]['fast'].arrived)
        self.assertEqual(op.sites['A']['owner'],0)
        self.assertEqual(op.score[0],350)
        self.assertNotIn('A',op.destinations(0,fast))
        tick(op,sides,0,'fast','B')
        tick(op,sides,1)
        seen=op.view(1,sides)['routes'][0][0]
        self.assertNotIn('point',seen)
        self.assertNotIn('eta',seen)
        self.assertEqual(op.view(0,sides)['routes'][0][0]['point'],'B')
        engagements=[]
        tick(op,sides,0)
        tick(op,sides,1,engage=lambda name,a,b: engagements.append((name,a.uid,b.uid)))
        self.assertEqual(engagements,[('B','fast','slow')])
        self.assertTrue(op.sites['B']['disputed'])

    def test_unopposed_invader_cuts_off_income_before_taking_the_site(self):
        from wows_training.duel_conquest import Passage
        op=chart()
        blue, red=unit('blue'),unit('red','BB')
        sides=[SimpleNamespace(board=[blue]),SimpleNamespace(board=[red])]
        site=op.sites['B']
        site.update(owner=0,tick_progress_seconds=2)
        op.passages[1]['red']=Passage(site['u'],site['v'],'B',arrived=True)
        for seat in (0,1):
            tick(op,sides,seat)
        self.assertEqual(op.score,[300,300])
        self.assertEqual((site['owner'],site['pressure'],site['tick_progress_seconds']),(0,1,2))

    def test_unseen_alternate_courses_have_identical_enemy_and_observer_packets(self):
        from copy import deepcopy
        from test_duel_equipment import battlefield
        left, blue, _ = battlefield(('dusk',),('dawn',))
        left.conquest = chart()
        right = deepcopy(left)
        uid = blue['dusk'].uid
        for game, destination in ((left, 'A'), (right, 'C')):
            game.apply(0, {'type':'end','contest':uid,'point':destination})
        for audience in (1, None):
            self.assertEqual(left.view(audience), right.view(audience))
        for game in (left, right):
            game.apply(1, {'type':'end'})
        for audience in (1, None):
            self.assertEqual(left.view(audience), right.view(audience))
        self.assertNotEqual(left.view(0)['conquest']['routes'], right.view(0)['conquest']['routes'])

    def test_forward_gunnery_respects_visibility_range_transit_and_contact_damage(self):
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import Passage
        game, blue, red=battlefield(('dusk',),('dawn',))
        game.conquest=op=chart()
        a,b=blue['dusk'],red['dawn']
        site=op.sites['C']
        def positioned(card,side,u,v,arrived):
            op.passages[side][card.uid]=Passage(u,v,'C',arrived)
        opts=lambda: [act for act in game.legal_actions(0) if act.get('card')==a.uid and act['type']=='attack']
        positioned(b,1,.98,.04,True)
        self.assertFalse(any(act['target']==b.uid for act in opts()))
        positioned(a,0,site['u'],site['v'],False)
        self.assertFalse(opts())
        positioned(a,0,site['u'],site['v'],True)
        positioned(b,1,site['u']-.33,site['v'],True)
        self.assertTrue(op._spotted(1,b,op.passages[1][b.uid],game._players))
        self.assertFalse(any(act['target']==b.uid for act in opts()))
        positioned(b,1,site['u'],site['v'],True)
        self.assertTrue(any(act['target']==b.uid for act in opts()))
        a.merit_bonus=3
        hp=[a.hp,b.hp]
        for seat in (0,1):
            op.end_turn(seat,None,None,game._players,0,game._objective_contact)
        self.assertLess(a.hp,hp[0]); self.assertLess(b.hp,hp[1])
        self.assertGreater(a.equipment.reloading,0)
        self.assertEqual(site['pressure'],1)
        self.assertTrue(site['disputed'])

    def test_carrier_and_hybrid_cannot_select_unseen_patrol_with_either_flagship_state(self):
        from test_duel_equipment import battlefield
        from wows_training.duel_conquest import Passage
        game, blue, red = battlefield(('ship_4179605488','flight'), ('dawn',))
        game.conquest = op = chart()
        victim = red['dawn']
        carriers = {c.uid for c in blue.values()}
        def directed():
            return [action for action in game.legal_actions(0) if action.get('card') in carriers
                    and action.get('target') == victim.uid and action['type'] == 'ability']
        self.assertEqual({action['card'] for action in directed()}, carriers)
        op.passages[1][victim.uid] = Passage(.99,.05,'C')
        for exposed in (False, True):
            if exposed:
                op.captured[0].add('A')
            self.assertEqual(game._flagship_exposed(1), exposed)
            self.assertEqual(directed(), [])
            before = game.revision
            with self.assertRaises(ValueError):
                game.apply(0, dict(type='ability',card=blue['flight'].uid,ability='flight',target=victim.uid))
            self.assertEqual(game.revision,before)

    def test_submarine_bearing_and_full_surveillance_have_different_chart_disclosures(self):
        from test_duel_equipment import battlefield, ability
        from wows_training.duel_conquest import Passage
        submarine = 'ship_4074158064'
        game, blue, red = battlefield((submarine,), (submarine,))
        game.conquest = op = chart()
        scout, victim = blue[submarine], red[submarine]
        scout.equipment.opening_wait.clear()  # The submarine locator is ready in this mid-battle position.
        victim.equipment.depth = 'periscope'
        op.passages[1][victim.uid] = Passage(.97,.08,'B')
        self.assertFalse(op.view(0, game._players)['routes'][1])
        ability(game,scout,'hydrophone')
        self.assertTrue(victim.equipment.contact)
        self.assertFalse(op.view(0, game._players)['routes'][1])
        contact = game.view(0)['players'][1]['board'][0]
        self.assertEqual(set(contact), {'lane','hidden','bearing','contact_id'})
        self.assertIn(dict(type='ability',card=scout.uid,ability='sonar_ping',target=contact['contact_id']),
                      game.legal_actions(0))
        ability(game,scout,'sub_surveillance')
        seen = op.view(0, game._players)['routes'][1]
        self.assertEqual([s['uid'] for s in seen], [victim.uid])
        self.assertNotIn('point', seen[0])

    def test_release_sinking_and_score_end_conditions(self):
        op=chart()
        a,b=unit('a'),unit('b')
        sides=[SimpleNamespace(board=[a]),SimpleNamespace(board=[b])]
        tick(op,sides,0,'a','A')
        op.ship_sunk(0,a)
        self.assertIsNone(op.pending[0])
        self.assertEqual(op.losses,[1,0])
        self.assertEqual(op.score,[240,340])
        op.score=[999,1000]
        self.assertEqual(op.outcome(),(1,'舰队比分达到 1000'))
        op.score=[0,212]
        self.assertEqual(op.outcome(),(1,'敌方比分归零'))
        op.score=[71,75]
        op.losses=[0,6]
        self.assertEqual(op.outcome(),(0,'敌方舰船全部击沉'))
        op.losses=[6,6]
        self.assertEqual(op.outcome()[0],'draw')

    def test_native_tick_remainder_advances_in_each_action_interval(self):
        op = ConquestGame(random.Random(1))
        site = op.points[0]
        site.update(owner=0, interval_seconds=9, points_per_tick=4)
        sides = [SimpleNamespace(board=[]), SimpleNamespace(board=[])]
        for step, (gain, remainder) in enumerate(((8, 2), (16, 4), (24, 6))):
            tick(op,sides,step % 2)
            self.assertEqual(op.score, [300 + gain, 300])
            self.assertEqual(site['tick_progress_seconds'], remainder)
            self.assertEqual(op.remaining_seconds, 1200 - TURN_TIME_SECONDS * (step + 1))

    def test_last_dispute_resolves_before_time_tiebreak(self):
        op = chart()
        first = unit('first', 'BB')
        second = unit('second', 'DD', 80)
        players = [SimpleNamespace(board=[first]), SimpleNamespace(board=[second])]
        op.remaining_seconds = 2 * TURN_TIME_SECONDS
        op.score = [330, 300]
        tick(op,players,0,'first','A')
        self.assertIsNone(op.outcome())
        tick(op,players,1,'second','B')
        self.assertEqual(op.score, [330, 350])
        self.assertEqual(op.outcome(), (1, '对局时间耗尽，舰队比分领先'))
        op.score = [1110, 1130]
        self.assertEqual(op.outcome(), (1, '对局时间耗尽，舰队比分领先'))
        self.assertEqual(op.view()['score'], [1110, 1130])
        op.score = [350, 350]
        self.assertEqual(op.outcome(), ('draw', '对局时间耗尽，双方比分相同'))

    def test_engine_counts_only_completed_action_turns_and_stops_after_sixty(self):
        game = DuelGame(seed=1, battle_mode='conquest', config={'hp_percent': 200})
        while game.phase == 'mulligan':
            game.apply(game.actor, {'type': 'mulligan', 'cards': []})
        self.assertEqual(game.conquest.remaining_seconds, MATCH_TIME_SECONDS)
        first = game._players[game.actor]
        hull = next(card for card in first.hand + first.deck if card.spec.key == 'tide')
        if hull in first.deck:
            first.deck.remove(hull)
            first.hand.append(hull)
        game.apply(game.actor, {'type': 'play', 'card': hull.uid})
        self.assertEqual(game.conquest.remaining_seconds, MATCH_TIME_SECONDS)
        for step, command in enumerate((8, 8, 10, 10, 11, 11) + (12,) * 54, 1):
            self.assertEqual(game._players[game.actor].max_energy, command)
            game.apply(game.actor, {'type': 'end'})
            self.assertEqual(game.conquest.remaining_seconds, MATCH_TIME_SECONDS - step * TURN_TIME_SECONDS)
            self.assertEqual(game.phase, 'main' if step < 60 else 'finished')
        self.assertEqual((game.winner, game.victory_reason), ('draw', '对局时间耗尽，双方比分相同'))
        self.assertEqual([p.turns for p in game._players], [30, 30])

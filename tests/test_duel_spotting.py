"""Surface sight, concealment gunnery and the seat-visible data contract."""
import json
import unittest

from test_duel_conquest import chart
from test_duel_equipment import ability, battlefield
from wows_training.duel_conquest import Passage
from wows_training.duel_engine import choose_bot_action


class SpottingTests(unittest.TestCase):
    def setUp(self):
        self.game, blue, red = battlefield(('dusk','dawn'), ('squall','ship_3655284688'))
        self.game.conquest = chart()
        self.scout,self.heavy = blue.values()
        self.raider,self.cruiser = red.values()

    def test_blind_torpedo_hit_confirms_actual_damage_only_to_shooter(self):
        game, scout, hidden = self.game, self.scout, self.raider
        self.assertTrue(game.view(0)['players'][1]['board'][0]['hidden'])
        before=hidden.hp
        game.apply(0,dict(type='ability',card=scout.uid,ability='torpedo',lanes=[0,1]))
        while game._torpedo_waves:
            game.apply(game.actor,dict(type='end'))
        own=game.view(0)
        reports=[e for e in own['events'] if e['type']=='torpedo_contact']
        self.assertEqual(len(reports),1)
        report=reports[0]
        self.assertEqual(set(report),{'id','revision','type','seat','amount','text'})
        self.assertEqual(report['amount'],before-hidden.hp)
        self.assertGreater(report['amount'],0)
        self.assertTrue(own['players'][1]['board'][0]['hidden'])
        self.assertNotIn(hidden.uid,json.dumps(own))
        for viewer in (1,None):
            self.assertFalse(any(e['type']=='torpedo_contact' for e in game.view(viewer)['events']))

    def test_blind_torpedo_hit_absorbed_by_hydro_still_confirms_contact(self):
        game, scout, hidden=self.game,self.scout,self.raider
        game.apply(0,dict(type='ability',card=scout.uid,ability='torpedo',lanes=[0,1,2]))
        before=hidden.hp
        while game._torpedo_waves:
            hidden.equipment.hydro=True
            game.apply(game.actor,dict(type='end'))
        reports=[e for e in game.view(0)['events'] if e['type']=='torpedo_contact']
        self.assertEqual([e['amount'] for e in reports],[0])
        self.assertEqual(hidden.hp,before)

    def test_two_frontline_destroyers_light_the_battleships_without_revealing_each_other(self):
        g = self.game
        for side, (own,foe) in enumerate(((self.scout,self.raider),(self.raider,self.scout))):
            view = g.view(side)
            self.assertEqual(view['players'][1-side]['board'][0],{'hidden':True,'lane':0})
            self.assertFalse(view['players'][side]['board'][0]['visibility']['detected'])
            self.assertTrue(view['players'][1-side]['board'][1]['visibility']['detected'])
            self.assertNotIn(foe.uid,json.dumps(view))
            self.assertNotIn(foe.spec.ship_id,view['players'][1-side]['deployed_ship_ids'])
        audience = g.view(None)
        self.assertTrue(all(p['board'][0]['hidden'] for p in audience['players']))
        self.assertEqual([round(c.combat_profile['detect_km'],1) for c in (
            self.scout,self.heavy,self.raider,self.cruiser)], [5.6,14.1,7.0,10.6])

    def test_opening_hidden_shot_is_first_then_counterfires_and_fades_after_one_clock_tick(self):
        g, dd, target = self.game, self.scout, self.cruiser
        before = g.view(0)['attack_previews'][dd.uid][target.uid]
        self.assertEqual(before['initiative'],'attacker')
        self.assertTrue(before['opened_from_concealment'] and before['bloom_detected'] and before['can_counter'])
        # A survivor can meaningfully return fire.
        dd.hp=20
        g.apply(0,dict(type='attack',card=dd.uid,target=target.uid))
        self.assertLess(dd.hp,20)
        seen=g.view(1)['players'][0]['board'][0]
        self.assertEqual(seen['uid'],dd.uid)
        self.assertEqual(seen['visibility']['bloom_turns'],1)
        self.assertEqual(dd.burn_turns, 1)  # Incomparable returned HE against a destroyer.
        self.assertAlmostEqual(seen['visibility']['range_km'], 11.37 + 2, places=2)
        g.apply(0,dict(type='end'))
        self.assertEqual(g.view(1)['players'][0]['board'][0],{'hidden':True,'lane':0})
        self.assertEqual(dd.gun_bloom_km,0.)

    def test_both_battleships_require_their_destroyers_to_spot_the_other_at_sixteen_km(self):
        game = self.game
        chart = game.conquest
        # Yamato --6-- Shimakaze --8-- Marceau --2-- Incomparable.
        for seat, ship, km in ((0,self.heavy,4),(0,self.scout,10),(1,self.raider,18),(1,self.cruiser,20)):
            chart.passages[seat][ship.uid] = Passage(km/40,.5,'B',True)
        for seat, battleship, scout, victim in ((0,self.heavy,self.scout,self.cruiser),
                                                (1,self.cruiser,self.raider,self.heavy)):
            game.active=game.actor=seat
            self.assertTrue(chart.spotted(1-seat,victim,game._players,observer=scout))
            self.assertFalse(chart.spotted(1-seat,victim,game._players,observer=battleship))
            self.assertTrue(game.view(seat)['players'][1-seat]['board'][0]['hidden'])
            preview=game.view(seat)['attack_previews'][battleship.uid][victim.uid]
            self.assertTrue(preview['shared_spot'])
            self.assertEqual(preview['chart_distance_km'],16.)

    def test_ambush_sinks_target_before_return_salvo_and_fuel_smoke_keeps_opener_hidden(self):
        g, dd, victim = self.game, self.scout, self.raider
        victim.gun_bloom_km=11.5
        victim.hp=1
        preview=g.view(0)['attack_previews'][dd.uid][victim.uid]['shells']['HE']
        self.assertEqual((preview['canceled_shot'],preview['retaliation']),('defender',0))
        victim.hp=10
        dd.equipment.smoke='fuel_smoke'
        preview=g.view(0)['attack_previews'][dd.uid][victim.uid]
        self.assertFalse(preview['bloom_detected'] or preview['can_counter'])
        self.assertTrue(preview['shared_spot'])
        g.apply(0,dict(type='attack',card=dd.uid,target=victim.uid))
        self.assertTrue(g.view(1)['players'][0]['board'][0]['hidden'])

    def test_burning_and_extinguished_surface_contact_and_shared_spot(self):
        g, dd, foe=self.game,self.scout,self.raider
        op=g.conquest
        for side,card,x in [(0,dd,.4),(0,self.heavy,.02),(1,foe,.56),(1,self.cruiser,.99)]:
            op.passages[side][card.uid]=Passage(x,.5,'B',True)
        self.assertTrue(op.spotted(1,foe,g._players))
        self.assertFalse(op.spotted(0,dd,g._players))
        dd.burn_turns=2
        visible=g.view(1)['players'][0]['board'][0]
        self.assertEqual(visible['visibility']['fire_bonus_km'],2)
        self.assertAlmostEqual(visible['visibility']['range_km'],7.589)
        self.assertTrue(g.view(0)['attack_previews'][self.heavy.uid][foe.uid]['shared_spot'])
        ability(g,dd,'hull_dcp')
        self.assertTrue(g.view(1)['players'][0]['board'][0]['hidden'])

    def test_unseen_deployment_and_equipment_do_not_leak_in_later_events_or_reconnect(self):
        g, dd, foe=self.game,self.scout,self.raider
        g._event('deploy',0,dd.spec.name+' 入列',card=dd.uid,key=dd.spec.key)
        g._event('status',0,dd.spec.name+' 使用舰装',card=dd.uid,key='signature')
        for seat in (1,None):
            packet=json.dumps(g.view(seat),ensure_ascii=False)
            self.assertNotIn(dd.uid,packet)
            self.assertNotIn(dd.spec.name,packet)
            self.assertNotIn(dd.spec.ship_id,packet)
        for level in ('cadet','standard','veteran'):
            self.assertIn(choose_bot_action(g.view(0),level),g.legal_actions(0))

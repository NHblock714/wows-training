from copy import deepcopy
from dataclasses import replace
import unittest

from wows_training import duel_sectors, duel_torpedoes
from wows_training.duel_conquest import Passage
from wows_training.duel_engine import DuelGame, TRAINING_SHIPS, choose_bot_action
from wows_training.duel_match import DEFAULT_MATCH


def game(lineup=None):
    table = DuelGame(seed=37, battle_mode='conquest', sector_battle=True, config=replace(DEFAULT_MATCH,ship_count=10),
                     lineups=(lineup,lineup))
    for side in (0,1):
        table.apply(side,dict(type='mulligan',cards=[]))
    return table


def berth(table, side, key, zone, lane):
    fleet = table._players[side]
    ship = next(c for c in fleet.deck+fleet.hand if c.spec.key == key)
    (fleet.deck if ship in fleet.deck else fleet.hand).remove(ship)
    fleet.board.append(ship)
    ship.sector,ship.lane,ship.ready = zone,lane,True
    chart = table.conquest
    chart._sector_cards[side][ship.uid] = ship
    if zone != 'home':
        chart.passages[side][ship.uid] = Passage(*chart.sectors.slot_position(side,zone,lane),zone,arrived=True)
    return ship


class SectorBattleTests(unittest.TestCase):
    def test_bot_evaluates_an_area_sortie_before_an_aircraft_has_contact_with_a_target(self):
        midway='ship_4179605488'
        table=game((midway,*TRAINING_SHIPS[:9]))
        carrier=berth(table,0,midway,'A',1)
        view=table.view(0)
        launches=[a for a in view['legal'] if a.get('sector') and a.get('card')==carrier.uid and 'target' not in a]
        self.assertTrue(launches)
        for difficulty in ('cadet','standard','veteran'):
            selected=choose_bot_action(dict(view,legal=launches),difficulty)
            self.assertIn(selected,launches)
    def test_home_and_each_site_independently_hold_four_and_travel_reserves_a_berth(self):
        table = game()
        for lane,key in enumerate(('reef','dusk','wake')):
            berth(table,0,key,'A',lane)
        outgoing = berth(table,0,'dawn','home',0)
        stay = berth(table,0,'tide','home',1)
        berth(table,0,'meridian','B',0)
        origin = table.conquest._position(0,outgoing.uid)
        table.apply(0,dict(type='end',contest=outgoing.uid,point='A'))
        self.assertEqual((outgoing.sector,outgoing.lane), ('A',3))
        self.assertEqual(table.conquest._position(0,outgoing.uid), origin)
        self.assertNotIn('A',table.conquest.destinations(0,stay))
        own = table.view(0)
        self.assertEqual((len(own['players'][0]['board']),own['board_limit']), (6,10))
        self.assertEqual(sum(c['lane']==0 for c in own['players'][0]['board']), 2)
        self.assertTrue(next(c for c in own['players'][0]['board'] if c['uid']==outgoing.uid)['in_transit'])
        for _ in range(15):
            table.apply(table.actor,dict(type='end'))
            if table.conquest.passages[0][outgoing.uid].arrived:
                break
        self.assertEqual(table.conquest._position(0,outgoing.uid), table.conquest.sectors.slot_position(0,'A',3))
        while table.actor != 0:
            table.apply(1,dict(type='end'))
        self.assertFalse(any(a['type']=='withdraw' for a in table.legal_actions(0)))
        table.apply(0,dict(type='end',contest=outgoing.uid,point='home'))
        self.assertIn('A',table.conquest.destinations(0,stay))
        self.assertEqual((outgoing.lane,outgoing.sector), (3,'home'))
        self.assertIn(outgoing,table._players[0].board)

    def test_full_home_blocks_deployment_and_same_lane_in_another_sector_survives_swap(self):
        table = game()
        local = [berth(table,0,key,'home',lane) for lane,key in enumerate(('tide','dusk','reef','wake'))]
        away = berth(table,0,'dawn','B',1)
        p = table._players[0]
        new = next(c for c in p.deck+p.hand if c.spec.key=='foam')
        if new in p.deck:
            p.hand.append(p.deck.pop(p.deck.index(new)))
        deploy = dict(type='play',card=new.uid)
        self.assertNotIn(deploy,table.legal_actions(0))
        table.apply(0,dict(type='reposition',card=local[0].uid,lane=1))
        self.assertEqual((away.sector,away.lane,len(p.board)),('B',1,5))
        self.assertEqual([c.lane for c in local], [1,0,2,3])
        table.apply(0,dict(type='end'))
        table.apply(1,dict(type='end'))
        self.assertNotIn('home',table.conquest.destinations(0,away))
        table.apply(0,dict(type='end',contest=local[0].uid,point='A'))
        table.apply(1,dict(type='end'))
        table.apply(0,deploy)
        self.assertEqual((new.sector,new.lane,len(p.board)),('home',1,6))

    def test_world_distance_controls_gun_range_preview_and_seeded_resolution(self):
        table = game()
        gun = berth(table,0,'dawn','B',1)
        target = berth(table,1,'dawn','B',1)
        chart = table.conquest
        source = chart._position(0,gun.uid)
        direction = 1 if source[0] < .5 else -1
        chart.passages[1][target.uid].arrived = False
        target.equipment.radar_designated = True
        def preview(km):
            r=chart.passages[1][target.uid]
            r.u,r.v=source[0]+direction*km/chart.layout['width_km'],source[1]
            return table.view(0)['attack_previews'].get(gun.uid,{}).get(target.uid)
        near = preview(3)
        far = preview(15)
        self.assertIsNotNone(far)
        self.assertEqual((near['chart_distance_km'],far['chart_distance_km']),(3,15))
        self.assertGreater(near['hit_chance'],far['hit_chance'])
        self.assertIsNone(preview(40))
        preview(15)
        outcomes=set()
        for seed in range(20):
            trial=deepcopy(table)
            trial._rng.seed(seed)
            trial.apply(0,dict(type='attack',card=gun.uid,target=target.uid,shell='HE'))
            event=next(e for e in trial._events if e['type']=='hit' and e.get('card')==gun.uid)
            outcomes.add(event['missed'])
            self.assertEqual(event['hit_chance'],far['hit_chance'])
        self.assertEqual(outcomes,{True,False})

    def test_sector_torpedo_blind_aim_and_crossing_contact_between_positions(self):
        table = game()
        launcher = berth(table,0,'dusk','A',0)
        target = berth(table,1,'dawn','B',0)
        chart = table.conquest
        end = chart.sectors.slot_position(1,'A',1)
        sign = 1 if end[0] < .5 else -1
        distance = duel_torpedoes.profile(launcher)['speed_knots'] * .16
        start = end[0]+sign*distance/chart.layout['width_km'],end[1]
        halfway = (start[0]+end[0])/2
        chart.passages[0][launcher.uid] = Passage(*start,'A')
        chart.passages[1][target.uid] = Passage(halfway,end[1]+2/chart.layout['height_km'],'B')
        choice=dict(type='ability',card=launcher.uid,ability='torpedo',sector='A',lanes=[1])
        table.apply(0,choice)
        wave=table._torpedo_waves[0]
        self.assertEqual(wave.sector,'A')
        self.assertEqual(table.view(1)['torpedo_waves'],[])
        self.assertAlmostEqual(chart._distance(*wave.origin,*wave.targets[1]),distance)
        # Both endpoints of this moving battleship are off the chosen lane. Its path crosses
        # the salvo in the middle of the turn, before that salvo reaches A's vacant second berth.
        chart.passages[1][target.uid].v = end[1]-2/chart.layout['height_km']
        before=target.hp
        duel_torpedoes.advance_sector_waves(table,1)
        self.assertLess(target.hp,before)
        self.assertFalse(table._torpedo_waves)
        # Both ships' assigned slots are zero. The moving target crosses the track
        # broadside, so its actual course, rather than either slot, selects the belt.
        hit = next(e for e in table._events if e.get('impact')=='torpedo')
        self.assertEqual((hit['target'],hit['torpedo_section'],hit['torpedo_aspect_deg'],hit['torpedo_protection_pct']),
                         (target.uid,'midship',90.,55))

    def test_range_forecast_is_repeatable_and_uses_one_draw_per_lane_for_the_whole_voyage(self):
        self.assertEqual([duel_sectors.torpedo_hit_chance(km,20) for km in (0,8,14,20,21)],
                         [1.,1.,.825,.65,.65])
        table = game()
        source = berth(table,0,'dusk','A',0)
        victim = berth(table,1,'dawn','A',0)
        chart = table.conquest
        end = chart._position(1,victim.uid)
        sign = 1 if end[0] < .5 else -1
        distance = 19.
        chart.passages[0][source.uid] = Passage(end[0]+sign*distance/chart.layout['width_km'],end[1],'A')
        shot=dict(type='ability',card=source.uid,ability='torpedo',sector='A',lanes=[0])
        profile = next(a for a in table.view(0)['players'][0]['board'][0]['abilities'] if a['key']=='torpedo')
        expected = profile['sector_aim']['A']['0']['hit_chance']
        self.assertEqual(expected,duel_sectors.torpedo_hit_chance(distance,profile['range_km']))
        self.assertIsNone(profile['sector_aim']['A']['0']['evasion_chance'])
        self.assertEqual(profile['accuracy_curve'],{'full_range_fraction':.4,'edge_chance':.65})
        results=[]
        for seed in (1,2,1):
            trial=deepcopy(table)
            trial._rng.seed(seed)
            trial.apply(0,shot)
            state=trial._rng.getstate()
            self.assertEqual(trial.view(0)['torpedo_waves'][0]['tracks'][0]['hit_chance'],expected)
            self.assertEqual(trial.view(1)['torpedo_waves'],[])
            while trial._torpedo_waves:
                duel_torpedoes.advance_sector_waves(trial,1)
            self.assertEqual(state,trial._rng.getstate())
            hits=[e for e in trial._events if e.get('impact')=='torpedo']
            if hits:
                self.assertEqual(hits[0]['base_hit_chance'],expected)
                self.assertEqual(hits[0]['torpedo_hit_chance'],
                                 round(expected*(1-hits[0]['evasion_chance']),3))
            results.append(bool(hits))
        self.assertEqual(results,[True,False,True])

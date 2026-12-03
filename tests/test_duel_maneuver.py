from copy import deepcopy
from dataclasses import replace
from math import cos, radians, sin
import unittest
from unittest.mock import patch

from test_duel_sectors import berth, game
from test_duel_equipment import battlefield
import test_duel_air_patrols
from wows_training import duel_sectors, duel_torpedoes
from wows_training.duel_conquest import Passage
from wows_training.duel_engine import TRAINING_SHIPS, catalog


def torpedo_table(key='dawn', aspect=90):
    lineup = None if key in TRAINING_SHIPS else (key,*TRAINING_SHIPS[:9])
    table = game(lineup)
    shooter = berth(table,0,'dusk','A',0)
    target = berth(table,1,key,'A',0)
    target.equipment.radar_designated = True
    chart = table.conquest
    x,y = chart._position(1,target.uid)
    direction = radians(chart.heading_deg(1,target) + aspect)
    width,height = chart.layout['width_km'],chart.layout['height_km']
    chart.passages[0][shooter.uid] = Passage(x-sin(direction)*4/width,y+cos(direction)*4/height,'A')
    return table,shooter,target


def aim_at_slot(table, ship):
    card = next(c for c in table.view(0)['players'][0]['board'] if c['uid']==ship.uid)
    return next(a for a in card['abilities'] if a['key']=='torpedo')['sector_aim']['A']['0']


class ManeuverTests(unittest.TestCase):
    def test_rarity_changes_salvo_and_counter_previews_without_canceling_maneuver(self):
        table = game()
        firing = berth(table,0,'dawn','A',1)
        defending = berth(table,1,'tide','A',1)
        for ship in (firing,defending):
            ship.hp = 40
        def preview():
            return table.view(0)['attack_previews'][firing.uid][defending.uid]['shells']['HE']
        plain = preview()
        defending.spec = replace(defending.spec,rarity='紫')
        firing.spec = replace(firing.spec,rarity='金')
        rare = preview()
        self.assertAlmostEqual(rare['base_hit_chance'] - plain['base_hit_chance'],.04)
        self.assertAlmostEqual(rare['evasion_chance'] - plain['evasion_chance'],.03)
        self.assertAlmostEqual(rare['counter_evasion_chance'] - plain['counter_evasion_chance'],.04)
        rolls = [(rare[k+'hit_chance'] + rare[k+'base_hit_chance']) / 2 for k in ('','counter_')]
        with patch.object(table._rng,'random',side_effect=rolls):
            table.apply(0,dict(type='attack',card=firing.uid,target=defending.uid,shell='HE'))
        hits = [e for e in table._events if e.get('impact')=='cannon']
        self.assertTrue(all(e['missed'] and e['evaded'] for e in hits))
        self.assertCountEqual([e['evasion_bonus'] for e in hits],[.03,.04])

    def test_air_torpedo_accuracy_at_cap_offsets_rarity_only(self):
        from wows_training.duel_squadrons import torpedo_forecast
        table, carrier, target, _, _, sector = test_duel_air_patrols.SectorAirTests().battle('ship_4279220208')
        key = next(w['launch'] for w in carrier.equipment.hangar.groups.values() if w['kind']=='Bomber')
        table.apply(0,dict(type='ability',card=carrier.uid,ability=key,sector=sector))
        plain = torpedo_forecast(table,0,carrier,key,target)
        target.spec = replace(target.spec,rarity='红')
        red = torpedo_forecast(table,0,carrier,key,target)
        carrier.spec = replace(carrier.spec,rarity='金')
        gilded = torpedo_forecast(table,0,carrier,key,target)
        self.assertAlmostEqual(plain['hit_chance']-red['hit_chance'],.05)
        self.assertAlmostEqual(gilded['hit_chance']-red['hit_chance'],.04)
        self.assertEqual(gilded['base_hit_chance'],1.)
        self.assertEqual(gilded['evasion_offset'],.04)
        self.assertEqual(gilded['evasion_bonus'],.01)
        self.assertLess(gilded['hit_chance'],plain['hit_chance'])

    def test_departed_torpedo_retains_launchers_rarity_without_predicting_hidden_target(self):
        table, firing, target = torpedo_table()
        target.spec = replace(target.spec,rarity='红')
        firing.spec = replace(firing.spec,rarity='金')
        order = dict(type='ability',card=firing.uid,ability='torpedo',sector='A',lanes=[0])
        known = aim_at_slot(table,firing)
        self.assertEqual((known['evasion_offset'],known['evasion_bonus']),(.04,.01))
        target.equipment.radar_designated = False
        target.equipment.smoke = 'smoke'
        blind = aim_at_slot(table,firing)
        self.assertNotIn('target',blind)
        self.assertIsNone(blind['evasion_chance'])
        target.equipment.radar_designated = True
        with patch.object(table._rng,'random',return_value=.01):
            table.apply(0,order)
        firing.spec = replace(firing.spec,rarity='白')
        sea_track = table.view(0)['torpedo_waves'][0]['tracks'][0]
        self.assertEqual(sea_track['hit_chance'],known['hit_chance'])
        duel_torpedoes.advance_sector_waves(table,1)
        hit = next(e for e in table._events if e.get('impact')=='torpedo')
        self.assertEqual((hit['hit_chance'],hit['evasion_offset']),(known['hit_chance'],.04))

    def test_previously_reliable_weapons_can_be_dodged_by_rarity_advantage(self):
        midway = 'ship_4179605488'
        for source,key,defender,kind in (
            ('battery','secondary','dawn','secondary'),
            (midway,'asw','ship_4074158064','asw'),
            ('flight','flight','dawn','air'),
            (midway,'Fighter','dawn','air'),
            (midway,'Dive','dawn','air'),
        ):
            with self.subTest(weapon=key):
                table, blue, red = battlefield((source,),(defender,))
                ship,target = blue[source],red[defender]
                if key in ('Fighter','Dive'):
                    key = next(g['launch'] for g in ship.equipment.hangar.groups.values() if g['kind']==key)
                order = dict(type='ability',card=ship.uid,ability=key,target=target.uid)
                def preview():
                    return table.view(0)['weapon_previews'][ship.uid][key][target.uid]
                self.assertEqual(preview()['hit_chance'],1.)
                target.spec = replace(target.spec,rarity='红')
                self.assertEqual(preview()['hit_chance'],.95)
                ship.spec = replace(ship.spec,rarity='蓝')
                self.assertEqual(preview()['hit_chance'],.97)
                before_hp = target.hp
                with patch.object(table._rng,'random',return_value=.98):
                    table.apply(0,order)
                self.assertEqual(target.hp,before_hp)
                hit = next(e for e in table._events if e['type']=='hit')
                self.assertEqual((hit['impact'],hit['amount'],hit['hit_chance'],hit['evaded']),(kind,0,.97,True))

    def test_all_hulls_project_exact_evidence_including_zero_and_unknown(self):
        ships = [c for c in catalog() if c['kind']=='ship']
        self.assertEqual((len(ships),sum(c['combat_profile']['torpedo_protection_pct'] is not None for c in ships)),
                         (273,208))
        for card in ships:
            profile = card['combat_profile']
            self.assertEqual(profile['torpedo_protection_pct'],duel_torpedoes.torpedo_protection(card['ship_id']))
            self.assertTrue(all(profile[k] > 0 for k in ('speed_knots','turning_radius_m','rudder_s')))

    def test_evasion_uses_each_native_stat_distance_boost_and_paid_reposition(self):
        table = game()
        swift = berth(table,0,'dusk','A',1)
        slow = berth(table,1,'dawn','A',0)
        evade = duel_sectors.target_evasion
        self.assertGreater(evade(swift,12),evade(slow,12))
        self.assertGreater(evade(swift,12),evade(swift,2))
        self.assertGreater(evade(swift,12,torpedo=True),evade(swift,12))
        before = evade(swift,12)
        swift.equipment.sprinted = True
        self.assertGreater(evade(swift,12),before)
        swift.equipment.sprinted = False
        for key,change in [('speed_knots',-10),('turning_radius_m',100),('rudder_s',3)]:
            stats = dict(swift.combat_profile)
            stats[key] += change
            with patch.object(type(swift),'combat_profile',stats):
                self.assertLess(evade(swift,12),before,key)
        table.apply(0,dict(type='reposition',card=swift.uid,lane=2))
        self.assertTrue(swift.equipment.evading)
        self.assertGreater(evade(swift,12),before)
        self.assertAlmostEqual(evade(swift,12)/2,evade(swift,12,locked=True),delta=.001)
        table.apply(0,dict(type='end'))
        self.assertTrue(swift.equipment.evading)
        table.apply(1,dict(type='end'))
        self.assertFalse(swift.equipment.evading)
        swift.equipment.free_reposition = True
        table.apply(0,dict(type='reposition',card=swift.uid,lane=1))
        self.assertFalse(swift.equipment.evading)

    def test_cannon_counter_and_objective_forecast_equal_resolved_chances(self):
        table = game()
        attacker = berth(table,0,'dawn','A',1)
        target = berth(table,1,'tide','A',1)
        for ship in (attacker,target):
            ship.hp = 40
        def shot():
            return table.view(0)['attack_previews'][attacker.uid][target.uid]['shells']['HE']
        straight = shot()
        target.equipment.evading = attacker.equipment.evading = True
        preview = shot()
        self.assertEqual((preview['damage'],preview['evasion_penalty']),(straight['damage'],0))
        self.assertLess(preview['hit_chance'],straight['hit_chance'])
        self.assertLess(preview['counter_hit_chance'],straight['counter_hit_chance'])
        self.assertEqual(preview['expected_retaliation'],round(preview['retaliation']*preview['counter_hit_chance'],2))
        contact_table = deepcopy(table)
        # A roll in the interval between effective and base accuracy is a real dodge.
        rolls = [(preview[k+'hit_chance']+preview[k+'base_hit_chance'])/2 for k in ('','counter_')]
        with patch.object(table._rng,'random',side_effect=rolls):
            table.apply(0,dict(type='attack',card=attacker.uid,target=target.uid,shell='HE'))
        hits = [e for e in table._events if e.get('impact')=='cannon']
        self.assertEqual(len(hits),2)
        for i,event in enumerate(hits):
            self.assertEqual(event['amount'],0)
            self.assertTrue(event['missed'] and event['evaded'])
            for field in ('hit_chance','base_hit_chance','evasion_chance'):
                self.assertEqual(event[field],preview[('counter_' if i else '')+field])
        objectives = contact_table.view(0)['objective_previews']['A']
        b,r = (p.board[0] for p in contact_table._players)
        contact_table._objective_contact('A',b,r)
        actual = [e for e in contact_table._events if e.get('point')=='A' and e['type']=='hit']
        self.assertEqual(len(actual),len(objectives))
        for event,prediction in zip(actual,objectives):
            for field in ('card','target','base_hit_chance','evasion_chance','hit_chance'):
                self.assertEqual(event[field],prediction[field])
            self.assertEqual(event['amount'],0 if event['missed'] else prediction['damage'])

    def test_torpedo_belt_depends_on_actual_angle_and_preserves_unknown_ratings(self):
        for key,aspect,section,belt in (('dawn',0,'ends',0),('dawn',90,'midship',55),
                                        ('dusk',90,'midship',0),('ship_4279220208',90,'midship',None)):
            with self.subTest(key=key,aspect=aspect):
                table,ship,target = torpedo_table(key,aspect)
                target.equipment.hydro = True
                aim = aim_at_slot(table,ship)
                self.assertEqual((aim['target'],aim['torpedo_section'],aim['torpedo_protection_pct']),
                                 (target.uid,section,belt))
                self.assertAlmostEqual(aim['torpedo_aspect_deg'],aspect,places=1)
                with patch.object(table._rng,'random',return_value=0):
                    table.apply(0,dict(type='ability',card=ship.uid,ability='torpedo',sector='A',lanes=[0]))
                track = table.view(0)['torpedo_waves'][0]['tracks'][0]
                self.assertEqual(track['hit_chance'],aim['hit_chance'])
                duel_torpedoes.advance_sector_waves(table,1)
                hit = next(e for e in table._events if e.get('impact')=='torpedo')
                for field in ('hit_chance','base_hit_chance','evasion_chance','torpedo_protection_pct',
                              'torpedo_section','torpedo_aspect_deg'):
                    self.assertEqual(aim[field],hit[field])
                self.assertEqual(hit['amount'],aim['damage_by_width'][0])
                expected_saved = None if belt is None else 2 if belt else 0
                self.assertEqual(hit['torpedo_protection_saved'],expected_saved)
                self.assertEqual(hit['torpedo_hydro_saved'],1 if belt else 2)

    def test_initiative_only_interrupts_the_second_shot_if_the_first_actually_hits(self):
        table = game()
        b = berth(table,0,'dawn','A',1)
        r = berth(table,1,'dawn','A',1)
        r.hp = 1
        b.equipment.initiative_prepared = True
        action = dict(type='attack',card=b.uid,target=r.uid,shell='HE')
        preview = table.view(0)['attack_previews'][b.uid][r.uid]['shells']['HE']
        self.assertEqual((preview['interrupt_on_hit'],preview['canceled_shot']),('defender',None))
        expected = min(b.hp,preview['retaliation'])*preview['counter_hit_chance']*(1.-preview['hit_chance'])
        self.assertEqual(preview['expected_retaliation'],round(expected,2))
        for first,returns_fire in ((0.,False),(.999,True)):
            trial = deepcopy(table)
            with patch.object(trial._rng,'random',side_effect=(first,0.)):
                trial.apply(0,action)
            self.assertEqual(bool([e for e in trial._events if e.get('retaliation')]),returns_fire)

    def test_blind_aim_miss_and_track_match_empty_lane(self):
        occupied,ship,target = torpedo_table()
        target.equipment.radar_designated = False
        target.equipment.smoke = 'fuel_smoke'
        self.assertFalse(occupied.conquest.spotted(1,target,occupied._players))
        empty = deepcopy(occupied)
        empty._players[1].board.clear()
        projections = []
        for table in (occupied,empty):
            attacker = table._players[0].board[0]
            aim = aim_at_slot(table,attacker)
            self.assertIsNone(aim['evasion_chance'])
            self.assertNotIn('torpedo_section',aim)
            # Guarantee a miss by evasion for this otherwise perfectly aimed near-range lane.
            with patch.object(table._rng,'random',return_value=.999):
                table.apply(0,dict(type='ability',card=attacker.uid,ability='torpedo',sector='A',lanes=[0]))
            track = table.view(0)['torpedo_waves'][0]['tracks'][0]
            self.assertEqual(table.view(1)['torpedo_waves'],[])
            duel_torpedoes.advance_sector_waves(table,1)
            projections.append((aim,track,table.view(0)['events']))
        self.assertEqual(projections[0],projections[1])

    def test_miss_from_unseen_source_does_not_disclose_its_weapon_or_accuracy(self):
        table,shooter,target = torpedo_table()
        shooter.equipment.smoke = 'fuel_smoke'
        self.assertFalse(table.conquest.spotted(0,shooter,table._players))
        table._hit(0,1,target,0,source=shooter.uid,impact='cannon',missed=True,evaded=True,hit_chance=.6)
        event = next(e for e in reversed(table.view(1)['events']) if e['type']=='hit')
        self.assertTrue(event['missed'] and event['evaded'])
        self.assertFalse({'impact','card','hit_chance','evasion_chance'}.intersection(event))

    def test_air_dropped_torpedo_uses_local_approach_and_preserves_interception_on_a_dodge(self):
        base,carrier,target,hidden,_,zone = test_duel_air_patrols.SectorAirTests().battle('ship_4279220208')
        key = next(w['launch'] for w in carrier.equipment.hangar.groups.values() if w['kind']=='Bomber')
        command = dict(type='ability',card=carrier.uid,ability=key)
        base.apply(0,dict(command,sector=zone))
        # Approach the target's beam from the public patrol center.
        chart = base.conquest
        x,y = chart.sectors.center(1,zone)
        chart.passages[1][target.uid] = Passage(x+2/chart.layout['width_km'],y,zone,course_deg=0.)
        self.assertEqual(chart.actual_sector(1,target),zone)
        target.equipment.hydro = target.equipment.pinged = target.equipment.air_cover = True
        view = base.view(0)['air_torpedo_previews'][carrier.uid][key]
        self.assertNotIn(hidden.uid,view)
        preview = view[target.uid]
        self.assertEqual((preview['torpedo_section'],preview['torpedo_protection_pct'],preview['chart_distance_km']),
                         ('midship',55,2.))
        self.assertEqual((preview['torpedo_protection_saved'],preview['torpedo_hydro_saved'],preview['damage']),
                         (1,2,0))
        self.assertEqual(base.view(1)['air_torpedo_previews'],{})
        for roll in (0., .999):
            trial = deepcopy(base)
            defender = next(s for s in trial._players[1].board if s.uid==target.uid)
            with patch.object(trial._rng,'random',return_value=roll):
                trial.apply(0,dict(command,target=target.uid))
            event = next(e for e in trial._events if e.get('air_torpedo'))
            self.assertEqual(event['hit_chance'],preview['hit_chance'])
            self.assertEqual(event['evaded'],roll >= preview['hit_chance'])
            self.assertEqual(defender.equipment.hydro,event['missed'])
            self.assertFalse(defender.equipment.air_cover)
            self.assertTrue(any(e['type']=='aa_fire' for e in trial._events))

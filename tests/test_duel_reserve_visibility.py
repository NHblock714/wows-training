import unittest

from test_duel_sectors import berth, game
from wows_training import duel_torpedoes
from wows_training.duel_conquest import Passage
from wows_training.duel_engine import TRAINING_SHIPS
from wows_training.duel_squadrons import AirPatrol


class ReserveProtectionTests(unittest.TestCase):
    def test_berth_hides_all_contact_channels_and_deflects_off_target_actions(self):
        table = game()
        own = berth(table, 0, 'reef', 'A', 0)
        berth(table, 0, 'dusk', 'A', 1)
        target = berth(table, 1, 'tide', 'home', 0)
        chart = table.conquest
        gear = target.equipment
        gear.contact = gear.directly_detected = gear.radar_designated = True
        own.equipment.sensor_ticks['radar'] = 2
        chart.air_patrols.append(AirPatrol(0, own.uid, 'flight', 'home'))
        table._sync_screens_and_sensors()
        chart.observe(table._players)
        for viewer in (0, None):
            v = table.view(viewer)
            self.assertEqual(v['players'][1]['board'], [{'hidden': True}])
            self.assertFalse(any(c['side']==1 for c in v['conquest']['contacts']))
            self.assertFalse(any(a.get('target') in (target.uid, table._bearing(1,target)) for a in v['legal']))
        ally = table.view(1)['players'][1]['board'][0]
        self.assertTrue(ally['in_reserve'])
        self.assertFalse(ally['visibility']['detected'])
        self.assertFalse(chart.gun_reaches(0, own, target.uid))
        self.assertFalse(target.equipment.radar_area or target.equipment.sonar_area)
        hp, events = target.hp, len(table._events)
        for weapon in ('torpedo','cannon','secondary','asw','air'):
            table._hit(0, 1, target, 3, source=own.uid, impact=weapon)
        self.assertEqual((target.hp,len(table._events)),(hp,events))

    def test_own_ship_uses_consumables_while_weapons_and_home_aims_are_unavailable(self):
        table = game(tuple(dict.fromkeys(('flight', *TRAINING_SHIPS)))[:10])
        cruiser = berth(table, 0, 'reef', 'home', 0)
        destroyer = berth(table, 0, 'dusk', 'home', 1)
        carrier = berth(table, 0, 'flight', 'home', 2)
        opponent = berth(table, 1, 'dawn', 'A', 2)
        opponent.equipment.radar_designated = True
        chart = table.conquest
        safe = table.legal_actions(0)
        self.assertFalse(any(a['type']=='attack' or a.get('ability') in ('flight','torpedo','asw','secondary') for a in safe))
        for ship in (destroyer, carrier):
            self.assertTrue(chart.in_reserve(0,ship))
        radar = dict(type='ability',card=cruiser.uid,ability='radar')
        table.apply(0,radar)
        self.assertGreater(cruiser.equipment.sensor_ticks['radar'],0)
        self.assertFalse(chart.in_reserve(1,opponent))
        for ship in (destroyer, carrier):
            ship.sector = 'B'
        actions = table.legal_actions(0)
        self.assertTrue(any(a.get('ability')=='flight' for a in actions))
        self.assertTrue(any(a.get('ability')=='torpedo' for a in actions))
        self.assertFalse(any(a.get('sector')=='home' for a in actions))

    def test_departing_and_returning_ships_gain_protection_only_while_docked(self):
        table = game()
        ship = berth(table,1,'tide','home',1)
        chart = table.conquest
        ship.equipment.radar_designated = True
        home = chart._position(1,ship.uid)
        ship.sector,ship.lane = 'B',2
        route = chart.passages[1][ship.uid] = Passage(*home, 'B', origin_sector='home',origin_lane=1)
        self.assertTrue(chart.in_reserve(1,ship))
        self.assertFalse(chart.spotted(1,ship,table._players))
        route.u += .001
        chart.observe(table._players)
        seen = table.view(0)
        ferry, = seen['players'][1]['board']
        self.assertTrue(ferry['in_transit'])
        self.assertFalse(ferry['in_reserve'])
        self.assertNotEqual(ferry['sector'],'home')
        public, = seen['conquest']['routes'][1]
        self.assertNotIn('point',public)
        pos = chart._position(1,ship.uid)
        ship.sector,ship.lane = 'home',0
        chart.passages[1][ship.uid] = Passage(*pos,'home',origin_sector='B',origin_lane=2)
        self.assertFalse(chart.in_reserve(1,ship))
        chart.passages[1].pop(ship.uid)
        chart.observe(table._players)
        hidden = table.view(0)
        self.assertEqual(hidden['players'][1]['board'],[{'hidden':True}])
        ghost, = hidden['conquest']['contacts']
        self.assertEqual((ghost['status'],ghost['u'],ghost['v']),('last_seen',round(pos[0],4),round(pos[1],4)))
        self.assertEqual(hidden['conquest']['routes'][1],[])

    def test_existing_wave_cannot_hit_a_ship_that_docked_and_existing_fire_still_ticks(self):
        table = game()
        source = berth(table,0,'dusk','A',0)
        target = berth(table,1,'dawn','A',0)
        table.apply(0,dict(type='ability',ability='torpedo',card=source.uid,sector='A',lanes=[0]))
        wave, = table._torpedo_waves
        # Reproduce a returning ship sitting directly on the path of an already launched wave.
        chart = table.conquest
        chart.passages[1].pop(target.uid)
        target.sector = 'home'
        position = chart._position(1,target.uid)
        wave.origin, wave.targets[0] = (position[0]-.005,position[1]), position
        wave.previous_ships[target.uid] = position
        wave.aim_rolls[0] = 0.
        hp = target.hp
        duel_torpedoes.advance_sector_waves(table,1)
        self.assertEqual(target.hp,hp)
        self.assertFalse(any(e.get('impact')=='torpedo' or e['type']=='torpedo_contact' for e in table.view(0)['events']))
        table.apply(0,dict(type='end'))
        target.burn_turns = 1
        table.apply(1,dict(type='end'))
        self.assertEqual(target.hp,hp-1)

    def test_marseille_fires_once_on_first_front_arrival_against_a_local_visible_ship(self):
        for local in (True, False):
            with self.subTest(has_visible_local=local):
                table = game()
                chart = table.conquest
                marseille = berth(table,0,'cape','home',3)
                resident = berth(table,1,'dawn','B' if local else 'C',2)
                screened = berth(table,1,'tide','B',0)
                screened.equipment.smoke = 'fuel_smoke'
                resident.equipment.radar_designated = True
                resident.equipment.reloading = marseille.equipment.reloading = 6
                table.apply(0,dict(type='end',contest=marseille.uid,point='B'))
                self.assertFalse(any(e.get('key')=='arrival_salvo' for e in table._events))
                # Last short leg, then run the real arrival callback during the opposing action.
                route = chart.passages[0][marseille.uid]
                route.u,route.v = chart.sectors.slot_position(0,'B',marseille.lane)
                route.u -= .001
                table.apply(1,dict(type='end'))
                shots = [e for e in table._events if e.get('key')=='arrival_salvo']
                self.assertEqual([e['target'] for e in shots], [resident.uid] if local else [])
                self.assertIn(marseille.uid,table._spent_arrival_salvos)
                screened.equipment.smoke = ''
                table._arrival_salvos([(0,marseille)])
                self.assertEqual([e for e in table._events if e.get('key')=='arrival_salvo'],shots)

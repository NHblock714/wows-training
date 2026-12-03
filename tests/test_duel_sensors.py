import unittest
from copy import deepcopy

from test_duel_equipment import ability, battlefield, next_side
from test_duel_sectors import berth, game as sector_game
from wows_training import duel_sectors, duel_sensors
from wows_training.duel_engine import CATALOG, TRAINING_SHIPS
from wows_training.duel_conquest import Passage, conquest_pool
from wows_training.duel_sector_layout import SectorLayout
from wows_training.duel_smoke import Cloud
from wows_training import duel_torpedoes
from test_duel_conquest import chart
from wows_training.duel_fleet_catalog import HULLS


class ShipSensorTests(unittest.TestCase):
    def test_sector_hydro_uses_each_ship_and_each_wave_actual_position(self):
        game, blue, red = battlefield(('meridian','dusk','dawn'), ('tide','dusk'))
        game.conquest = op = chart()
        # The test chart has hand-named points independent of the registered fixture.
        op.layout['layout_id']='sensor-test'
        op.sectors = SectorLayout(op.layout)
        scanner, near, far = blue.values()
        close_shooter, distant_shooter = red.values()
        for side, cards in enumerate((blue,red)):
            for card in cards.values():
                op._sector_cards[side][card.uid]=card
        center=(.52,.5)
        positions=[center,(.525,.5),(.85,.5),(.53,.5),(.91,.5)]
        for unit, pos in zip((*blue.values(),*red.values()),positions):
            side=0 if unit in blue.values() else 1
            unit.sector='B' if side==0 else 'C'
            op.passages[side][unit.uid]=Passage(*pos, destination=unit.sector)
        # Both hostile salvos are headed toward the very same berth.
        for enemy in red.values():
            duel_torpedoes.launch(game,1,enemy,[0],'B')
        for ally in (near,far):
            ally.mined=ally.equipment.pinged=True
        from wows_training import duel_equipment
        duel_equipment.activate(game,0,scanner,'hydro',None)
        duel_sensors.synchronize(game)
        self.assertFalse(near.mined or near.equipment.pinged)
        self.assertTrue(far.mined and far.equipment.pinged)
        self.assertTrue(near.equipment.hydro)
        self.assertFalse(far.equipment.hydro)
        self.assertTrue(close_shooter.equipment.sonar_area)
        self.assertFalse(distant_shooter.equipment.sonar_area)
        first,second=game._torpedo_waves
        self.assertEqual((first.detected_lanes,second.detected_lanes),({0},set()))
        self.assertEqual([w['id'] for w in duel_torpedoes.public_waves(game,0)],[first.id])

    def test_every_fitted_module_is_backed_by_its_hull_profile(self):
        for hull in HULLS.values():
            for key in set(hull['abilities']) & {'radar','hydro','hull_dcp'}:
                self.assertGreater(duel_sensors.profile(hull['ship_id'], key)['cooldown_s'], 0)

    def test_partial_detection_never_discloses_the_other_lane_or_salvo_damage(self):
        first, blue, red = battlefield(('dusk',), ('meridian',))
        second = deepcopy(first)
        for game, lanes in ((first, [0]), (second, [0, 1])):
            game.apply(0, dict(type='ability', card=blue['dusk'].uid, ability='torpedo', lanes=lanes))
            next_side(game)
            game.apply(1, dict(type='ability', card=red['meridian'].uid, ability='hydro'))
        self.assertEqual(first.view(1), second.view(1))
        self.assertEqual(first.view(None), second.view(None))
        wave = second.view(1)['torpedo_waves'][0]
        self.assertEqual((wave['lanes'], wave['lane_count'], wave['damage']), ([0],1,None))
        second.apply(1, dict(type='reposition', card=red['meridian'].uid, lane=1))
        self.assertEqual(second.view(1)['torpedo_waves'][0]['lanes'], [0,1])

    def test_short_radar_follows_the_facing_lane_until_its_native_timer_expires(self):
        salem = 'ship_3550394352'
        game, blue, red = battlefield((salem,),('dawn', 'foam', 'tide', 'dusk'))
        sensor = blue[salem]
        self.assertEqual(duel_sensors.profile(sensor.spec.ship_id, 'radar')['ship_range_km'], 8.5)
        with self.assertRaises(ValueError):
            ability(game, sensor, 'radar', red['dusk'])
        ability(game, sensor, 'radar')
        def locked():
            return {unit.lane for unit in red.values() if unit.equipment.radar_locked}
        self.assertEqual(locked(), {0,1})
        game.apply(0, dict(type='reposition',card=sensor.uid,lane=2))
        self.assertEqual(locked(), {1,2})
        next_side(game)
        self.assertEqual(locked(), {1,2})
        next_side(game)
        self.assertEqual(locked(), set())

    def test_native_radars_share_only_covered_surface_targets_through_smoke(self):
        submarine = 'ship_4074157872'
        own = {('A', 0), ('A', 1), ('A', 3)}
        with_edges = own | {('B', 0)}
        # A faces B's first enemy berth. The adjoining reserve remains protected.
        targets = sorted(with_edges | {('B', 2), ('C', 0), ('home', 0), ('home', 1)})
        for key, radius, expected in (
                ('ship_3550394352', 8.5, {('A',0),('A',1)}), ('shoal', 9., own),
                ('reef', 10., own), ('ship_4179539408', 12., with_edges)):
            with self.subTest(native_radius=radius):
                lineup = tuple(dict.fromkeys((key, submarine, *TRAINING_SHIPS)))[:10]
                table = sector_game(lineup)
                source = berth(table, 0, key, 'A', 1)
                chart = table.conquest
                self.assertEqual(duel_sensors.profile(source.spec.ship_id,'radar')['ship_range_km'], radius)
                hulls = {slot: berth(table, 1, ship_key, *slot)
                         for slot, ship_key in zip(targets, lineup[2:])}
                sub = berth(table, 1, submarine, 'A', 2)
                sub.equipment.depth = 'periscope'
                for (zone,lane), ship in hulls.items():
                    position = None if zone == 'home' else chart._position(1,ship.uid)
                    table.smoke.clouds.append(Cloud('smoke',1,100,.3,None,lane if position is None else None,position))
                    ship.equipment.initiative_prepared = True
                table._sync_screens_and_sensors()
                self.assertTrue(all(c.get('hidden') for c in table.view(0)['players'][1]['board']))
                ability(table,source,'radar')
                self.assertEqual({slot for slot,ship in hulls.items() if ship.equipment.radar_locked}, expected)
                self.assertEqual({slot for slot,ship in hulls.items() if not ship.equipment.initiative_prepared}, expected)
                expected_uids = {hulls[slot].uid for slot in expected}
                view = table.view(0)
                self.assertEqual({c['uid'] for c in view['players'][1]['board'] if not c.get('hidden')}, expected_uids)
                self.assertEqual({s.uid for s in table._players[1].board if chart.spotted(
                    1,s,table._players,observer=source)}, expected_uids)
                self.assertEqual({e['target'] for e in view['events'] if e.get('key')=='radar_lock'}, expected_uids)
                self.assertFalse(sub.equipment.radar_locked)
                # One screen disperses on the change of watch, giving the other
                # commander a view of the scanner and legal shots against it.
                table.smoke.clouds[0].remaining_s = 1
                next_side(table)
                previews = table.view(1)['attack_previews']
                for slot in (('A',0),('A',1)):
                    attacker = hulls[slot]
                    report = previews[attacker.uid][source.uid]
                    self.assertTrue(report['can_counter'])
                    counter = duel_sectors.gun_forecast(source,attacker,report['chart_distance_km'],locked=slot in expected)
                    self.assertEqual(report['counter_hit_chance'],counter['hit_chance'])

    def test_radar_edges_follow_each_layout_and_enemy_seat_even_if_the_berth_is_empty(self):
        table = sector_game()
        chart = table.conquest
        source = berth(table,0,'reef','home',2)
        for layouts in conquest_pool().values():
            for layout in layouts:
                chart.sectors = sectors = SectorLayout(layout)
                for zone in sectors.zones:
                    source.sector = zone
                    for seat in (0,1):
                        with self.subTest(layout=layout['layout_id'], zone=zone, seat=seat):
                            local = {} if zone == 'home' else {zone:[0,1,2,3]}
                            narrow = {} if zone == 'home' else {zone:[2]}
                            self.assertEqual(duel_sensors.radar_footprint(chart,seat,source,8.99), narrow)
                            self.assertEqual(duel_sensors.radar_flanks(chart,seat,source,8.99),
                                             {} if zone=='home' else {zone:[1,3]})
                            for radius in (9,11.99):
                                self.assertEqual(duel_sensors.radar_footprint(chart,seat,source,radius),local)
                                self.assertEqual(duel_sensors.radar_flanks(chart,seat,source,radius),{})
                            result = duel_sensors.radar_footprint(chart,seat,source,12)
                            self.assertEqual(set(result),{other for other in chart.sectors.zones
                                                        if other != 'home' and sectors.adjacent(zone,other)})
                            for neighbor,lanes in result.items():
                                if neighbor == zone:
                                    self.assertEqual(lanes,local[zone])
                                    continue
                                distances = [sectors.distance_km(sectors.center(seat,zone),
                                                 sectors.slot_position(1-seat,neighbor,i)) for i in range(4)]
                                self.assertEqual(lanes,[distances.index(min(distances))])

    def test_short_radar_picks_only_one_occupied_flank_without_revealing_occupancy_in_preview(self):
        salem = 'ship_3550394352'
        table = sector_game((salem,*TRAINING_SHIPS[:9]))
        sensor = berth(table,0,salem,'A',1)
        red = [berth(table,1,key,'A',lane) for lane,key in enumerate(('tide','dusk','reef','dawn'))]
        for ship in red:
            ship.equipment.smoke = 'fuel_smoke'
        def preview(game):
            owner=game.view(0)
            self.assertTrue(all(row.get('hidden') for row in owner['players'][1]['board']))
            return next(a for a in owner['players'][0]['board'][0]['abilities'] if a['key']=='radar')
        expected=preview(table)
        self.assertEqual((expected['radar_coverage'],expected['radar_flanks']),({'A':[1]},{'A':[0,2]}))
        cases=[(),(0,),(2,),(0,2)]
        for empty in cases:
            alternate=deepcopy(table)
            for lane in empty:
                alternate._players[1].board[lane].sector='C'
            self.assertEqual(preview(alternate),expected)
            ability(alternate,alternate._players[0].board[0],'radar')
            seen={c.lane for c in alternate._players[1].board if c.equipment.radar_area}
            sides={0,2}-set(empty)
            self.assertEqual(len(seen),1+bool(sides))
            self.assertIn(1,seen)
            self.assertLessEqual(seen-{1},sides)

        chosen=set()
        for seed in range(8):
            trial=deepcopy(table)
            source=trial._players[0].board[0]
            trial._rng.seed(seed)
            ability(trial,source,'radar')
            known={c.uid for c in trial._players[1].board if c.equipment.radar_area}
            self.assertEqual(len(known),2)
            chosen.update(known-{red[1].uid})
            state=trial._rng.getstate()
            for seat in (None,1,0,0):
                trial.view(seat)
                duel_sensors.synchronize(trial)
                self.assertEqual({c.uid for c in trial._players[1].board if c.equipment.radar_area},known)
            self.assertEqual(trial._rng.getstate(),state)
        self.assertEqual(chosen,{red[0].uid,red[2].uid})

    def test_hydro_at_five_km_lights_only_the_facing_berth_and_short_hydro_only_reveals_torpedoes(self):
        for key, radius in (('daring',3.),('reef',5.),('meridian',6.)):
            with self.subTest(key=key):
                table=sector_game()
                source=berth(table,0,key,'A',1)
                targets=[berth(table,1,k,zone,lane) for k,zone,lane in
                         [('dusk','A',0),('tide','A',1),('dawn','A',2),('reef','B',1)]]
                for target in targets:
                    target.equipment.smoke='fuel_smoke'
                data=duel_sensors.profile(source.spec.ship_id,'hydro')
                self.assertEqual(data['ship_range_km'],radius)
                # One inbound torpedo is at the scanner, even for Daring's 3 km hydro.
                duel_torpedoes.launch(table,1,targets[0],[1],'A')
                wave=table._torpedo_waves[-1]
                wave.origin=table.conquest._position(0, source.uid)
                ability(table,source,'hydro')
                expected={targets[1].uid} if radius>=5 else set()
                self.assertEqual({c.uid for c in targets if c.equipment.sonar_area},expected)
                self.assertEqual({c.uid for c in targets if table.conquest.spotted(1,c,table._players,observer=source)},expected)
                self.assertEqual({c['uid'] for c in table.view(0)['players'][1]['board'] if not c.get('hidden')},expected)
                self.assertIn(1,wave.detected_lanes)

    def test_deep_hydro_requires_both_the_opposed_berth_and_native_deep_range(self):
        submarine='ship_4074157872'
        table=sector_game((submarine,*TRAINING_SHIPS[:9]))
        source=berth(table,0,'reef','A',0)
        target=berth(table,1,submarine,'A',0)
        target.equipment.depth='deep'
        chart=table.conquest
        # Fix berth geometry to examine the kilometre threshold independently of the slot check.
        chart.sectors.rule=deepcopy(chart.sectors.rule)
        chart.sectors._by_name={z['id']:z for z in chart.sectors.rule['zones']}
        zone=chart.sectors._by_name['A']
        x,y=zone['positions'][0][0]
        width=chart.sectors.rule['width_km']
        ability(table,source,'hydro')
        for lane,km,detected in ((0,1.9,True),(0,2.1,False),(1,1.5,False)):
            with self.subTest(lane=lane,km=km):
                target.lane=lane
                zone['positions'][1][lane]=[x+km/width,y]
                duel_sensors.synchronize(table)
                self.assertEqual(target.equipment.sonar_area,detected)
                self.assertEqual(chart.spotted(1,target,table._players,observer=source),detected)

    def test_one_berth_scans_pick_a_surface_resident_then_the_nearest_passing_ship(self):
        submarine = 'ship_4074157872'
        for key,zone,lane in (('ship_3550394352','A',1), ('ship_4179539408','B',0), ('reef','A',1)):
            with self.subTest(scanner=key):
                table = sector_game(tuple(dict.fromkeys((key, submarine, *TRAINING_SHIPS)))[:10])
                chart = table.conquest
                source = berth(table,0,key,'A',1)
                source.equipment.smoke = 'smoke'  # Only radar can provide the emitting ship's sight.
                resident = berth(table,1,submarine,zone,lane)
                far = berth(table,1,'tide','home',3)
                near = berth(table,1,'dusk','C',0)
                x,y = chart.sectors.slot_position(1,zone,lane)
                for card,delta in ((far,.003),(near,.001)):
                    chart.passages[1][card.uid] = Passage(x+delta,y,card.sector,origin_sector='C',origin_lane=3)
                ability(table,source,'radar')
                def verify(wanted):
                    self.assertEqual({c.uid for c in (resident,near,far) if c.equipment.radar_area},wanted)
                    self.assertEqual({c.uid for c in (resident,near,far) if chart.spotted(
                        1,c,table._players,observer=source)},wanted)
                full_sector = key == 'reef'
                verify({resident.uid,near.uid,far.uid} if full_sector else {resident.uid})
                resident.equipment.depth = 'deep'
                duel_sensors.synchronize(table)
                verify({near.uid,far.uid} if full_sector else {near.uid})

    def test_short_radar_uses_the_ships_current_cell_not_the_sealed_destination(self):
        salem = 'ship_3550394352'
        table = sector_game((salem,*TRAINING_SHIPS[:9]))
        chart = table.conquest
        ship = berth(table,0,salem,'A',1)
        before = berth(table,1,'tide','A',1)
        passing = berth(table,1,'dusk','B',2)
        destination = berth(table,1,'reef','C',3)
        ability(table,ship,'radar')
        start = chart._position(0,ship.uid)
        route = Passage(*start,'C',origin_sector='A',origin_lane=1)
        ship.sector,ship.lane = 'C',3
        chart.passages[0][ship.uid] = route
        def verify(target):
            duel_sensors.synchronize(table)
            self.assertEqual({c.uid for c in table._players[1].board if c.equipment.radar_area},{target.uid})
        verify(before)
        route.u,route.v = chart.sectors.slot_position(0,'B',2)
        verify(passing)
        route.arrived = True
        verify(destination)

    def test_leaving_the_radar_cell_restores_smoke_and_records_last_contact(self):
        salem = 'ship_3550394352'
        for smoke in ('fixed_cloud','personal_exhaust'):
            with self.subTest(smoke=smoke):
                table = sector_game((salem,*TRAINING_SHIPS[:9]))
                chart = table.conquest
                source = berth(table,0,salem,'A',1)
                escort = berth(table,0,'dawn','A',2)
                target = berth(table,1,'tide','A',1)
                if smoke == 'fixed_cloud':
                    table.smoke.emit(table,1,target,'smoke')
                else:
                    target.equipment.smoke = 'fuel_smoke'
                self.assertFalse(chart.spotted(1,target,table._players))
                ability(table,source,'radar')
                self.assertTrue(chart.spotted(1,target,table._players))
                self.assertFalse(chart.spotted(1,target,table._players,observer=escort))
                self.assertTrue(table.view(0)['attack_previews'][escort.uid][target.uid]['shared_spot'])
                table.apply(0,dict(type='reposition',card=source.uid,lane=3))
                self.assertFalse(target.equipment.radar_locked)
                view = table.view(0)
                self.assertEqual(view['players'][1]['board'],[{'hidden':True}])
                self.assertEqual([m['status'] for m in view['conquest']['contacts'] if m['side']==1],['last_seen'])

    def test_standard_and_fast_dcp_charge_limit_and_recharge(self):
        kremlin = next(key for key,spec in CATALOG.items() if spec.ship_id == '4179572176')
        game, blue, _ = battlefield(('dawn',kremlin), ('daring',))
        standard, fast = blue['dawn'], blue[kremlin]
        def entry(ship):
            return next(a for a in ship.view()['abilities'] if a['key']=='hull_dcp')
        self.assertEqual((entry(standard)['unlimited'],entry(standard)['max_charges']), (True,None))
        self.assertEqual((entry(fast)['name'],entry(fast)['charges']), ('快速损害管制小组',4))
        for ship in (standard,fast):
            ship.burn_turns=1
            ability(game,ship,'hull_dcp')
            self.assertFalse(ship.burn_turns)
        self.assertEqual((entry(standard)['cooldown'],entry(fast)['cooldown']), (2,1))
        for _ in range(3):
            next_side(game)
            next_side(game)
            fast.burn_turns=1
            ability(game,fast,'hull_dcp')
        self.assertEqual(entry(fast)['charges'],0)
        self.assertEqual(entry(standard)['cooldown'],0)
        standard.mined=True
        ability(game,standard,'hull_dcp')
        self.assertTrue(entry(standard)['unlimited'])

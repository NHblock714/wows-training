import unittest

from test_duel_conquest import chart
from test_duel_equipment import ability, battlefield, next_side
from wows_training.duel_conquest import Passage
from wows_training.duel_sector_layout import SectorLayout
from wows_training import duel_smoke
from wows_training.duel_fleet_catalog import HULLS


class SmokeScreenTests(unittest.TestCase):
    def test_witnessed_smoke_keeps_its_station_but_hides_the_emitter(self):
        from test_duel_sectors import berth, game as sector_game
        table = sector_game()
        emitter = berth(table, 0, 'tide', 'B', 1)
        berth(table, 1, 'reef', 'B', 1)
        self.assertTrue(table._card_spotted(0, emitter))
        ability(table, emitter, 'smoke', emitter)
        enemy = table.view(1)
        self.assertEqual(enemy['players'][0]['board'], [{'hidden': True}])
        zone, = enemy['smoke_zones']
        self.assertEqual((zone['sector'], zone['lane']), ('B', 1))
        self.assertEqual(set(zone), {'kind','seat','remaining_s','radius_km','sector','lane','u','v'})
        table.apply(0, dict(type='reposition', card=emitter.uid, lane=2))
        self.assertEqual(table.view(1)['smoke_zones'], [zone])
        emitter.hp = 0
        table._sweep()
        table._sync_screens_and_sensors()
        self.assertEqual(table.view(1)['smoke_zones'], [zone])
        while table.smoke.clouds:
            next_side(table)
        self.assertEqual(table.view(1)['smoke_zones'], [])

    def test_unseen_emission_is_only_disclosed_on_later_contact_with_smoke(self):
        from test_duel_sectors import berth, game as sector_game
        table = sector_game()
        emitter = berth(table, 0, 'tide', 'C', 2)
        berth(table, 1, 'reef', 'A', 0)
        self.assertFalse(table._card_spotted(0, emitter))
        ability(table, emitter, 'smoke', emitter)
        self.assertFalse(table.view(1)['smoke_zones'])
        self.assertFalse(table.view(None)['smoke_zones'])
        emitter.equipment.radar_designated = True
        table._sync_screens_and_sensors()
        zone, = table.view(1)['smoke_zones']
        self.assertEqual((zone['sector'], zone['lane']), ('C', 2))
        emitter.equipment.radar_designated = False
        table._sync_screens_and_sensors()
        self.assertEqual(table.view(1)['smoke_zones'], [zone])

    def test_mobile_smoke_only_updates_at_observed_positions(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        for hull, kind in [('estuary', 'fuel_smoke'), ('vampire', 'creeping_smoke')]:
            with self.subTest(kind=kind):
                table = sector_game(tuple(dict.fromkeys((hull,'reef',*TRAINING_SHIPS)))[:10])
                emitter = berth(table, 0, hull, 'B', 0)
                berth(table, 1, 'reef', 'B', 0)
                self.assertTrue(table._card_spotted(0, emitter))
                ability(table, emitter, kind)
                first, = table.view(1)['smoke_zones']
                self.assertTrue(first['last_seen'])
                self.assertEqual((first['sector'],first['lane']), ('B',0))
                self.assertEqual(set(first), {'kind','seat','remaining_s','radius_km','sector','lane','u','v','last_seen'})
                table.apply(0, dict(type='reposition', card=emitter.uid, lane=2))
                self.assertEqual(table.view(1)['players'][0]['board'], [{'hidden':True}])
                self.assertEqual(table.view(1)['smoke_zones'], [first])
                self.assertEqual(table.view(None)['smoke_zones'], [first])
                self.assertEqual(table.view(0)['smoke_zones'][0]['lane'], 2)
                emitter.equipment.radar_designated = True
                table._sync_screens_and_sensors()
                visible, = table.view(1)['smoke_zones']
                self.assertEqual(visible['lane'], 2)
                self.assertNotEqual((first['u'],first['v']), (visible['u'],visible['v']))
                self.assertNotIn('last_seen', visible)
                emitter.equipment.radar_designated = False
                table._sync_screens_and_sensors()
                emitter.hp = 0
                table._sweep()
                self.assertFalse(table.view(0)['smoke_zones'])
                self.assertEqual(table.view(1)['smoke_zones'], [dict(visible,last_seen=True)])
                for _ in range(6):
                    table._advance_smoke()
                self.assertFalse(table.view(1)['smoke_zones'])

    def test_timed_smoke_stays_at_the_original_front_berth_on_a_swap(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        laffey = 'ship_3550361584'
        table = sector_game((laffey, *[k for k in TRAINING_SHIPS if k != laffey][:9]))
        source = berth(table,0,laffey,'B',0)
        relief = berth(table,0,'reef','B',1)
        berth(table,1,'tide','B',0)
        ability(table, source, 'timed_smoke')
        # A maneuver is the first committed action; the cloud forms before the swap.
        table.apply(0, dict(type='reposition',card=source.uid,lane=1))
        self.assertEqual((source.lane, relief.lane), (1, 0))
        self.assertIsNone(source.equipment.smoke_cover)
        self.assertTrue(relief.equipment.hidden)
        self.assertFalse(source.equipment.hidden)
        self.assertEqual(source.equipment.personal_smoke,'short_smoke')
        self.assertEqual(source.equipment.timed_remaining['timed_smoke'],60)
        observed = table.view(1)['players'][0]['board']
        self.assertIn({'hidden': True}, observed)
        self.assertEqual([c['uid'] for c in observed if c.get('uid')], [source.uid])
        zone, = table.view(0)['smoke_zones']
        self.assertEqual((zone['sector'], zone['lane'], zone['remaining_s']), ('B', 0, 20))
        self.assertEqual(table.view(1)['smoke_zones'], [zone])
        next_side(table)
        self.assertTrue(relief.equipment.hidden)
        self.assertEqual(len(table.smoke.clouds),1)
        next_side(table)
        self.assertFalse(relief.equipment.hidden)
        self.assertFalse(table.smoke.clouds)
        self.assertFalse(table.view(1)['smoke_zones'])
        self.assertIn(relief.uid, [c.get('uid') for c in table.view(1)['players'][0]['board']])

    def test_shared_target_fire_flips_only_heavy_guns_until_the_action_tick(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        for hull, heavy in (('reef', False), ('ship_3760142160', True), ('dawn', True)):
            with self.subTest(hull=hull):
                table = sector_game((hull, *[k for k in TRAINING_SHIPS if k != hull][:9]))
                shooter = berth(table,0,hull,'B',0)
                target = berth(table,1,'tide','B',0)
                target.hp = 90
                target.equipment.directly_detected = True
                table.smoke.emit_station(table,0,shooter,100,.45)
                self.assertTrue(table.view(1)['players'][0]['board'][0]['hidden'])
                preview = table.view(0)['attack_previews'][shooter.uid][target.uid]
                self.assertTrue(preview['shared_spot'])
                self.assertEqual((preview['bloom_detected'],preview['can_counter']),(heavy,heavy))
                table.apply(0,dict(type='attack',card=shooter.uid,target=target.uid))
                self.assertEqual(shooter.equipment.gun_smoke_bloom,heavy)
                self.assertEqual(table.view(1)['players'][0]['board'][0].get('uid'),shooter.uid if heavy else None)
                next_side(table)
                self.assertTrue(table.view(1)['players'][0]['board'][0]['hidden'])

    def test_smoked_ships_in_point_battle_use_shared_vision_and_real_gun_flash(self):
        from test_duel_sectors import berth, game as sector_game
        table = sector_game()
        shooter = berth(table,0,'dawn','B',0)
        target = berth(table,1,'reef','B',0)
        shooter.hp = target.hp = 90
        target.equipment.radar_designated = True
        table.smoke.emit_station(table,0,shooter,100,.45)
        self.assertEqual(table.conquest._forces(table.conquest.sites['B'],table._players)[0],[])
        forecast = table.view(0)['objective_previews']['B']
        self.assertEqual({s['card'] for s in forecast},{shooter.uid,target.uid})
        self.assertNotIn('B', table.view(1)['objective_previews'])
        # Resolve the same paired-round checkpoint used by the actual siege clock.
        next_side(table)
        target.equipment.radar_designated = True
        next_side(table)
        self.assertTrue(shooter.equipment.gun_smoke_bloom)
        self.assertGreater(target.equipment.reloading,0)
        self.assertEqual(table.view(1)['players'][0]['board'][0]['uid'],shooter.uid)

    def test_entering_or_receiving_smoke_during_a_gun_bloom_uses_the_same_caliber_threshold(self):
        from test_duel_sectors import berth, game as sector_game
        from wows_training.duel_engine import TRAINING_SHIPS
        for hull, heavy in (('ship_3760142160', True), ('reef', False)):
            for personal in (False, True):
                with self.subTest(hull=hull, personal=personal):
                    support = 'ship_3550360912' if personal else 'tide'
                    lineup = tuple(dict.fromkeys((hull, support, 'tide', *TRAINING_SHIPS)))[:10]
                    table = sector_game(lineup)
                    shooter = berth(table,0,hull,'B',0)
                    ally = berth(table,0,support,'B',1)
                    target = berth(table,1,'tide','B',0)
                    # The only enemy lookout is in smoke; the shooter's team has a shared contact.
                    target.equipment.smoke = 'smoke'
                    target.equipment.directly_detected = True
                    target.hp = 90
                    def enemy_sees_shooter():
                        return any(c.get('uid') == shooter.uid for c in table.view(1)['players'][0]['board'])
                    if not personal:
                        ability(table, ally, 'smoke', ally)
                    self.assertTrue(table.view(0)['attack_previews'][shooter.uid][target.uid]['shared_spot'])
                    table.apply(0,dict(type='attack',card=shooter.uid,target=target.uid))
                    self.assertGreater(shooter.gun_bloom_km, 0)
                    self.assertFalse(enemy_sees_shooter())
                    if personal:
                        ability(table, ally, 'signature', shooter)
                    else:
                        table.apply(0,dict(type='reposition',card=shooter.uid,lane=1))
                    self.assertTrue(shooter.equipment.physical_smoke)
                    self.assertEqual(enemy_sees_shooter(), heavy)
                    next_side(table)
                    self.assertTrue(shooter.equipment.hidden)
                    self.assertFalse(enemy_sees_shooter())
    def test_fitted_smoke_uses_native_radius_and_duration(self):
        for hull in HULLS.values():
            for kind in set(hull['abilities']).intersection(duel_smoke.KINDS):
                data = duel_smoke.profile(hull['ship_id'], kind)
                self.assertGreater(data['duration_s'], 0, hull['name'])
                self.assertGreater(data['radius_km'], 0, hull['name'])
                self.assertEqual(data['duration_s'], data['linger_s'] if kind == 'smoke' else data['working_s'])

    def test_anchored_cloud_outlasts_emitter_and_uses_exact_expiry(self):
        game, blue, _ = battlefield(('tide', 'cape'), ('tide',))
        emitter, replacement = blue.values()
        ability(game, emitter, 'smoke', emitter)
        initial = emitter.view()['smoke_cover']['remaining_s']
        emitter.hp = 0
        game._sweep()
        game.apply(0, dict(type='reposition', card=replacement.uid, lane=0))
        self.assertTrue(replacement.equipment.hidden)
        self.assertEqual(game.view(0)['smoke_zones'][0]['lane'], 0)
        elapsed = 0
        while elapsed + 20 < initial:
            next_side(game)
            elapsed += 20
            self.assertEqual(replacement.view()['smoke_cover']['remaining_s'], initial-elapsed)
        next_side(game)
        self.assertFalse(replacement.equipment.hidden)
        self.assertEqual(game.view(0)['smoke_zones'], [])

    def test_dispatch_from_fixed_cloud_and_other_ship_enters_same_sea_position(self):
        game, blue, _ = battlefield(('tide', 'cape'), ('tide',))
        game.conquest = chart()
        op = game.conquest
        emitter, relief = blue.values()
        for ship in (emitter, relief):
            op.passages[0][ship.uid] = Passage(.2, .5, 'A', arrived=True)
        ability(game, emitter, 'smoke', emitter)
        self.assertTrue(relief.equipment.hidden)
        self.assertEqual(op._forces(op.sites['A'], game._players)[0], [])
        self.assertEqual(game.view(1)['smoke_zones'], [])
        game.apply(0, dict(type='end', contest=emitter.uid, point='B'))
        game.apply(1, dict(type='end'))
        self.assertGreater(op.passages[0][emitter.uid].u, .2)
        self.assertFalse(emitter.equipment.hidden)
        self.assertTrue(relief.equipment.hidden)
        zone, = game.view(0)['smoke_zones']
        self.assertEqual((zone['u'], zone['v']), (.2, .5))
        self.assertNotIn('lane', zone)
        self.assertNotIn('uid', zone)

    def test_moving_screens_travel_at_full_or_half_speed_and_stop_on_withdrawal(self):
        for key, kind, factor in [('estuary', 'fuel_smoke', 1.), ('vampire', 'creeping_smoke', .5)]:
            with self.subTest(kind=kind):
                game, blue, _ = battlefield((key,), ('dawn',))
                game.conquest = chart()
                op, ship = game.conquest, blue[key]
                stride = op._stride(ship)
                ability(game, ship, kind)
                self.assertEqual(op._stride(ship), stride*factor)
                self.assertFalse(any(a.get('guard') == ship.uid for a in game.legal_actions(0)))
                game.apply(0, dict(type='end', contest=ship.uid, point='B'))
                game.apply(1, dict(type='end'))
                route = op.passages[0][ship.uid]
                self.assertAlmostEqual(op._distance(.5, .84, route.u, route.v), stride*factor)
                if ship.equipment.smoke_cover:
                    zone, = game.view(0)['smoke_zones']
                    self.assertEqual((zone['u'], zone['v']), (round(route.u, 4), round(route.v, 4)))
                game.apply(0, dict(type='withdraw', card=ship.uid))
                self.assertIsNone(ship.equipment.smoke_cover)
                self.assertEqual(game.view(0)['smoke_zones'], [])

    def test_overlap_personal_fuel_and_fixed_screen_and_regain_cover_after_scan(self):
        game, blue, red = battlefield(('tide', 'estuary'), ('meridian',))
        ordinary, mobile = blue.values()
        radar = red['meridian']
        ability(game, ordinary, 'smoke', ordinary)
        game.apply(0, dict(type='reposition', card=mobile.uid, lane=0))
        ability(game, mobile, 'fuel_smoke')
        self.assertEqual(mobile.equipment.smoke, 'fuel_smoke')
        self.assertEqual(len(game.view(0)['smoke_zones']), 2)
        next_side(game)
        ability(game, radar, 'hydro')
        self.assertFalse(mobile.equipment.hidden)
        self.assertFalse(mobile.view()['smoke_cover']['screened'])
        game.apply(1, dict(type='reposition', card=radar.uid, lane=3))
        self.assertTrue(mobile.equipment.hidden)
        self.assertEqual(len(game.view(0)['smoke_zones']), 2)

    def test_reserving_a_berth_does_not_move_ship_out_of_home_cloud(self):
        game, blue, red = battlefield(('tide',),('dawn',))
        game.conquest=op=chart()
        op.layout['layout_id']='smoke-test'
        op.sectors=SectorLayout(op.layout)
        game.sector_battle=True
        for side, ships in enumerate((blue,red)):
            op._sector_cards[side].update((c.uid,c) for c in ships.values())
        ship=blue['tide']
        ability(game,ship,'smoke',ship)
        move=next(a for a in game.legal_actions(0) if a.get('contest')==ship.uid and a.get('point')=='A')
        game.apply(0,move)
        self.assertEqual(ship.sector,'A')
        self.assertTrue(ship.equipment.hidden)
        self.assertEqual(game.view(0)['smoke_zones'][0]['lane'],0)
        game.apply(1,dict(type='end'))
        self.assertFalse(ship.equipment.hidden)

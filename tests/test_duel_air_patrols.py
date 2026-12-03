import unittest

from test_duel_squadrons import button
from wows_training.duel_engine import DEFAULT_SHIPS, DuelGame
from wows_training.duel_conquest import Passage
from wows_training.duel_fleet_catalog import HULLS
from wows_training.duel_squadrons import air_detection_km


class SectorAirTests(unittest.TestCase):
    def battle(self, key):
        lineup = tuple(dict.fromkeys((key, *DEFAULT_SHIPS)))[:6]
        game = DuelGame(seed=39, first=0, battle_mode='conquest', sector_battle=True,
                        lineups=(lineup, DEFAULT_SHIPS))
        for side in (0,1):
            game.apply(side, dict(type='mulligan', cards=[]))
        chart = game.conquest
        layout = chart.sectors
        remote = max(chart.sites, key=lambda z: layout.distance_km(layout.center(0,'home'),layout.center(1,z)))
        other = next(z for z in chart.sites if z!=remote)
        def position(side, key, zone, lane):
            player = game._players[side]
            card = next(c for c in player.deck+player.hand if c.spec.key==key)
            (player.deck if card in player.deck else player.hand).remove(card)
            card.lane, card.sector = lane, zone
            player.board.append(card)
            chart._sector_cards[side][card.uid] = card
            return card
        ship = position(0, key, other, 1)
        # An allied support smoke blocks the carrier's own surface lookout.
        ship.equipment.smoke = 'smoke'
        target = position(1, 'dawn', remote, 1)
        hidden = position(1, 'tide', remote, 2)
        hidden.equipment.smoke = 'fuel_smoke'
        away = position(1, 'cape', other, 1)
        return game, ship, target, hidden, away, remote

    def test_recon_then_local_attack_spends_once_and_returns_to_last_seen(self):
        for key in ('flight', next(k for k,h in HULLS.items() if h['ship_id']=='4273977328')):
            with self.subTest(key=key):
                game, ship, target, hidden, away, remote = self.battle(key)
                launch = button(ship,'PAAB931','squadron') if ship.equipment.hangar else 'flight'
                base = dict(type='ability', card=ship.uid, ability=launch)
                player = game._players[0]
                player.energy = ship.equipment.definition(launch).cost
                before = ship.equipment.charges[launch]
                self.assertFalse(game.conquest.spotted(1,target,game._players))
                self.assertNotIn(dict(base,target=target.uid),game.legal_actions(0))
                game.apply(0,dict(base,sector=remote))
                self.assertEqual((player.energy,ship.equipment.charges[launch]),(0,before-1))
                self.assertTrue(game.conquest.spotted(1,target,game._players))
                self.assertFalse(game.conquest.spotted(1,hidden,game._players))
                self.assertFalse(game.conquest.spotted(1,away,game._players))
                strike = dict(base,target=target.uid)
                self.assertIn(strike,game.legal_actions(0))
                for invalid in (dict(base,target=away.uid),dict(base,target=hidden.uid),dict(base,target='flagship')):
                    self.assertNotIn(invalid,game.legal_actions(0))
                mark, = game.view(0)['conquest']['air_patrols']
                self.assertTrue(mark['strike_available'])
                self.assertNotIn('carrier',game.view(1)['conquest']['air_patrols'][0])
                hp = target.hp
                game.apply(0,strike)
                self.assertLess(target.hp,hp)
                self.assertEqual(player.energy,0)
                self.assertNotIn(strike,game.legal_actions(0))
                self.assertFalse(game.view(0)['conquest']['air_patrols'][0]['strike_available'])
                game.apply(0,dict(type='end'))
                q=game.view(0)['conquest']
                self.assertFalse(q['air_patrols'])
                self.assertFalse(game.conquest.spotted(1,target,game._players))
                self.assertTrue(any(c['label']==target.spec.name and c['status']=='last_seen' for c in q['contacts']))

    def test_patrol_never_spots_submerged_ship_and_can_return_without_striking(self):
        game, ship, target, _, _, remote = self.battle('flight')
        target.equipment.depth = 'deep'
        base = dict(type='ability',card=ship.uid,ability='flight')
        game.apply(0,dict(base,sector=remote))
        self.assertFalse(game.conquest.spotted(1,target,game._players))
        self.assertNotIn(dict(base,target=target.uid),game.legal_actions(0))
        game.apply(0,dict(type='end'))
        self.assertEqual(game.view(0)['conquest']['air_patrols'],[])

    def test_verified_air_concealment_covers_every_duel_hull(self):
        for ship in HULLS.values():
            self.assertGreater(air_detection_km(ship['ship_id']),0,ship['name'])

    def test_air_detects_the_current_track_and_respects_native_air_detect_radius(self):
        game, ship, _, traveler, _, remote = self.battle('flight')
        chart = game.conquest
        center = chart.sectors.center(1,remote)
        traveler.equipment.smoke = ''
        traveler.sector = 'home'  # Reserved destination, while the ship is passing the patrol.
        route = chart.passages[1][traveler.uid] = Passage(*center, destination='home')
        game.apply(0, dict(type='ability',card=ship.uid,ability='flight',sector=remote))
        self.assertTrue(chart.spotted(1, traveler, game._players))
        base = dict(type='ability',card=ship.uid,ability='flight',target=traveler.uid)
        self.assertIn(base, game.legal_actions(0))
        route.u += (air_detection_km(traveler.spec.ship_id)+.1) / chart.layout['width_km']
        self.assertFalse(chart.spotted(1, traveler, game._players))
        self.assertNotIn(base, game.legal_actions(0))

    def test_second_stage_still_triggers_target_air_defense_and_interception(self):
        key = next(k for k,h in HULLS.items() if h['ship_id']=='4273977328')
        game, carrier, target, _, _, remote = self.battle(key)
        target.equipment.air_cover = True
        launch = button(carrier,'PAAB931','squadron')
        base = dict(type='ability',card=carrier.uid,ability=launch)
        before = target.hp
        game.apply(0,dict(base,sector=remote))
        self.assertTrue(target.equipment.air_cover)
        self.assertEqual(carrier.equipment.charges[launch],1)
        game.apply(0,dict(base,target=target.uid))
        self.assertEqual(target.hp,before-1)
        self.assertFalse(target.equipment.air_cover)
        self.assertEqual(carrier.equipment.charges[launch],0)
        self.assertTrue(any(e['type']=='aa_fire' for e in game.view(0)['events']))

"""Persistent flooding through normal torpedo launches, DOT ticks and damage control."""
import unittest

from test_duel_equipment import ability, battlefield, end_before_impact, next_side
from test_duel_squadrons import button, key_for


RICHTHOFEN = key_for("4179605296")


def launch(game, ship):
    game.apply(0, dict(type='ability',card=ship.uid,ability='torpedo',lanes=[0]))


def flooded_pair(extra=()):
    game, blue, red = battlefield(('dusk','tide'),('dawn',*extra))
    victim = red['dawn']
    launch(game,blue['dusk'])
    # A concentrated and a divided salvo land together; both cross the flooding threshold.
    game.apply(0, dict(type='ability',card=blue['tide'].uid,ability='torpedo',lanes=[0,1]))
    end_before_impact(game,1)
    next_side(game)
    next_side(game)
    return game,red,victim


class FloodingTests(unittest.TestCase):
    def test_two_arrivals_make_one_tick_and_withdrawal_keeps_the_recoverable_leak(self):
        game, _, ship = flooded_pair()
        self.assertEqual((game.actor,ship.flood_turns,ship.hp),(1,1,2))
        starts=[e for e in game._events if e.get('key')=='flooding']
        self.assertEqual(len(starts),1)
        self.assertIn('flooding',[s['key'] for s in ship.view()['statuses']])
        game.apply(1,dict(type='withdraw',card=ship.uid))
        self.assertIn(ship,game._players[1].hand)
        next_side(game)
        self.assertEqual((ship.hp,ship.flood_turns),(1,0))
        self.assertEqual((ship.injuries.eligible['dot'],ship.injuries.ineligible['dot']), (1,0))
        self.assertEqual(len([e for e in game._events if e.get('impact')=='flooding']),1)
        for _ in range(2):
            next_side(game)
        self.assertEqual(ship.hp,1)

    def test_own_or_airdrop_dcp_prevents_tick(self):
        for airdrop in (False,True):
            with self.subTest(airdrop=airdrop):
                game, red, ship = flooded_pair((RICHTHOFEN,) if airdrop else ())
                if airdrop:
                    source=red[RICHTHOFEN]
                    ability(game,source,button(source,'PGAB902','air_dcp'),ship)
                else:
                    ability(game,ship,'hull_dcp')
                next_side(game)
                self.assertEqual((ship.hp,ship.flood_turns,ship.injuries.eligible['dot']), (2,0,0))

    def test_hydro_reduces_actual_damage_below_the_flood_threshold(self):
        game,blue,red=battlefield(('dusk',),('meridian',))
        target=red['meridian']
        launch(game,blue['dusk'])
        for audience in (1,None):
            self.assertEqual(game.view(audience)['torpedo_waves'],[])
            self.assertFalse(any(ev.get('key')=='flooding' for ev in game.view(audience)['events']))
        end_before_impact(game,1)
        ability(game,target,'hydro')
        self.assertEqual(game.view(1)['torpedo_waves'][0]['lanes'],[0])
        original=target.hp
        next_side(game)
        self.assertEqual((original-target.hp,target.flood_turns),(1,0))

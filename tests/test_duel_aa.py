import unittest
from unittest.mock import patch
from collections import Counter

from test_duel_equipment import battlefield, ability
from test_duel_squadrons import button, key_for
from wows_training.duel_aa import RATINGS
from wows_training.duel_fleet_catalog import HULLS


class HullAATests(unittest.TestCase):
    essex = key_for('4273977328')

    def test_all_hulls_have_verified_zero_unknown_or_positive_rating(self):
        self.assertEqual(set(RATINGS), {h['ship_id'] for h in HULLS.values()})
        self.assertEqual(Counter('unknown' if r['aa'] is None else 'active' if r['aa'] else 'none'
                                for r in RATINGS.values()), dict(active=212, none=19))
        self.assertEqual(HULLS[self.essex]['aa'], 4)
        self.assertEqual(HULLS['tide']['aa'], 2)

    def test_native_guns_do_not_interfere_with_attack_damage_or_other_squadrons(self):
        game, ours, theirs = battlefield((self.essex,), (self.essex,))
        source, target = ours[self.essex], theirs[self.essex]
        key = button(source, 'PAAB931', 'squadron')
        ability(game, source, key, target)
        self.assertEqual(target.hp, target.spec.hp - 2)
        self.assertEqual(source.equipment.charges[key], 0)
        self.assertEqual(source.equipment.charges[button(source,'PAAD931','squadron')],2)
        aa = next(e for e in game.view(0)['events'] if e['type']=='aa_fire')
        self.assertEqual((aa['card'],aa['target'],aa['readiness_loss']), (target.uid,source.uid,1))
        self.assertNotIn('intercept',[e.get('key') for e in game.view(0)['events']])

    def test_fighter_and_aa_resolve_independently_empty_reserve_defers_one_recovery(self):
        game, ours, theirs = battlefield((self.essex,), (self.essex,))
        source, target = ours[self.essex], theirs[self.essex]
        key = button(source, 'PAAB931', 'squadron')
        target.equipment.air_cover = True
        ability(game, source, key, target)
        self.assertEqual(target.hp, target.spec.hp - 1)
        self.assertIn(key, source.equipment.aa_recovery_debt)
        for expected in (0,0,1):
            source.equipment.refresh()
            self.assertEqual(source.equipment.charges[key],expected)

    def test_hybrid_temporarily_loses_reserve_then_recovers_one_use(self):
        game, ours, theirs = battlefield(('flight',), (self.essex,))
        source, target = ours['flight'], theirs[self.essex]
        ability(game, source, 'flight', target)
        self.assertEqual(source.equipment.charges['flight'],0)
        self.assertEqual(source.equipment.cooldowns['flight'],3)
        for expected in (0,0,1,1):
            source.equipment.refresh()
            self.assertEqual(source.equipment.charges['flight'],expected)

    def test_no_aa_for_virtual_flagship(self):
        game, ours, _ = battlefield((self.essex,), ('tide',))
        source=ours[self.essex]
        key=button(source,'PAAB931','squadron')
        game.apply(0,dict(type='ability',card=source.uid,ability=key,target='flagship'))
        self.assertEqual(source.equipment.charges[key],1)
        self.assertFalse(any(e['type']=='aa_fire' for e in game.view(0)['events']))

    def test_two_partial_exposures_stack_on_the_same_group(self):
        game, ours, theirs = battlefield((self.essex,), ('tide',))
        source, target = ours[self.essex], theirs['tide']
        key = button(source,'PAAB931','squadron')
        ability(game,source,key,target)
        self.assertEqual((source.equipment.aa_exposure[key],source.equipment.charges[key]),(2,1))
        source.equipment.refresh()
        source.equipment.refresh()
        game._players[0].energy=7
        ability(game,source,key,target)
        self.assertEqual((source.equipment.aa_exposure[key],source.equipment.charges[key]),(0,0))
        self.assertEqual([e['readiness_loss'] for e in game.view(0)['events'] if e['type']=='aa_fire'],[0,1])

    def test_unknown_and_confirmed_zero_hulls_do_not_supply_flak(self):
        target_key = next(key for key, stats in HULLS.items() if stats['aa'] == 0)
        for grade in (None, 0):
            game, ours, theirs = battlefield((self.essex,), (target_key,))
            source=ours[self.essex]
            key=button(source,'PAAB931','squadron')
            with patch.dict(RATINGS[theirs[target_key].spec.ship_id], {'aa': grade}):
                ability(game,source,key,theirs[target_key])
            self.assertFalse(any(e['type']=='aa_fire' for e in game.view(0)['events']))

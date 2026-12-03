import json
from pathlib import Path
import unittest

from test_duel_equipment import battlefield
from wows_training.duel_fleet_catalog import HULLS
from wows_training.duel_squadrons import GEAR


def key_for(ship_id):
    return next(k for k,h in HULLS.items() if h['ship_id'] == ship_id)


def button(card, group, effect):
    return next(a['key'] for a in card.view()['abilities'] if a['scope']=='squadron'
                and a['squadron']==group and a['effect']==effect)


def action(card, key, target=None):
    command = dict(type='ability',card=card.uid,ability=key)
    if target is not None:
        command['target'] = target if isinstance(target,str) else target.uid
    return command


class SquadronTests(unittest.TestCase):
    essex = key_for('4273977328')
    audacious = key_for('4074747856')
    richthofen = key_for('4179605296')

    def test_mounted_models_and_plane_specific_gear_match_all_native_cv_records(self):
        from wows_training.duel_engine import catalog
        source = Path(__file__).parents[1]/'src/wows_training/duel_squadron_metadata.json'
        native = json.loads(source.read_text('utf8'))['ships']
        cv_rows = [c for c in catalog() if c['ship_class']=='CV']
        self.assertEqual({c['ship_id'] for c in cv_rows},set(native))
        for card in cv_rows:
            planes = {p['index']:p for p in native[card['ship_id']] if p['selected']}
            self.assertEqual({g['key'] for g in card['squadrons']},set(planes))
            for group in card['squadrons']:
                p = planes[group['key']]
                with self.subTest(ship=card['name'], plane=p['index']):
                    self.assertEqual(group['aircraft'],p['name'])
                    self.assertEqual(group['name'],p['type_label'])
                    actual = {a['effect'] for a in card['abilities'] if a.get('squadron') == p['index']}
                    expected = {'squadron'}
                    for slot in p['slots']:
                        options = [v for v in slot['choices'] if v['type'] in GEAR]
                        if options and options[0].get('charges') != 0:
                            expected.add(GEAR[options[0]['type']][0])
                    self.assertEqual(actual,expected)
        e = next(c for c in cv_rows if c['ship_id']=='4273977328')
        smoke_groups = {a['squadron'] for a in e['abilities'] if a['effect']=='air_smoke'}
        self.assertEqual(smoke_groups, {'PAAD931','PAAF932'})
        self.assertEqual({a['squadron'] for a in e['abilities'] if a['effect']=='air_evade'},{'PAAB931'})
        self.assertEqual({a['scope'] for a in e['abilities'] if a['key'] in ('hull_fighter','hull_dcp')},{'hull'})

    def test_one_air_group_per_turn_hull_fighters_and_recovery_are_separate(self):
        g, blue, red = battlefield((self.essex,'tide'),('tide',))
        carrier, defender = blue[self.essex],red['tide']
        defender.equipment.air_cover = True
        ammo = carrier.equipment.charges
        bomber = button(carrier,'PAAB931','squadron')
        dive = button(carrier,'PAAD931','squadron')
        g.apply(0,action(carrier,bomber,defender))
        self.assertEqual(defender.hp,defender.spec.hp-1)
        self.assertFalse(defender.equipment.air_cover)
        self.assertEqual(ammo[bomber],0)
        self.assertEqual(ammo[dive],2)
        self.assertNotIn(action(carrier,dive,defender),g.legal_actions(0))
        self.assertIn(action(carrier,'hull_fighter'),g.legal_actions(0))
        g.apply(0,action(carrier,'hull_fighter'))
        self.assertTrue(carrier.equipment.air_cover)
        self.assertEqual(carrier.hp,carrier.spec.hp)
        g.apply(0,dict(type='end'))
        g.apply(1,dict(type='end'))
        self.assertEqual(ammo[bomber],0)
        self.assertIn(action(carrier,dive,defender),g.legal_actions(0))
        g.apply(0,action(carrier,dive,defender))
        g.apply(0,dict(type='end'))
        g.apply(1,dict(type='end'))
        self.assertEqual(ammo[bomber],1)
        self.assertEqual(ammo[dive],1)
        cooling=button(carrier,'PAAB931','air_cooling')
        g.apply(0,action(carrier,cooling))
        self.assertEqual(carrier.equipment.cooldowns[bomber],0)
        self.assertNotIn(action(carrier,button(carrier,'PAAD931','air_smoke'),blue['tide']),g.legal_actions(0))

    def test_air_smoke_evasion_and_targeted_repair_support(self):
        g, blue, red = battlefield((self.essex,'tide'),('tide',))
        carrier, target = blue[self.essex], red['tide']
        evade = button(carrier,'PAAB931','air_evade')
        bomber = button(carrier,'PAAB931','squadron')
        smoke = button(carrier,'PAAD931','air_smoke')
        self.assertFalse(any(a.get('ability')=='signature' and a['card']==carrier.uid for a in g.legal_actions(0)))
        g.apply(0,action(carrier,evade))
        self.assertNotIn(action(carrier,smoke,blue['tide']),g.legal_actions(0))
        self.assertFalse(any(a.get('ability')=='signature' and a['card']==carrier.uid for a in g.legal_actions(0)))
        target.equipment.air_cover = True
        g.apply(0,action(carrier,bomber,target))
        self.assertEqual((target.hp,carrier.equipment.charges[bomber]),(target.spec.hp-2,1))
        g.apply(0,dict(type='end'));g.apply(1,dict(type='end'))
        blue['tide'].guard=True
        g.apply(0,action(carrier,smoke,blue['tide']))
        self.assertEqual(blue['tide'].equipment.smoke,'smoke')
        self.assertFalse(blue['tide'].guard)
        self.assertIn(action(carrier,'signature',carrier),g.legal_actions(0))
        g.apply(0,dict(type='end'));g.apply(1,dict(type='end'))
        self.assertNotIn(action(carrier,'signature',carrier),g.legal_actions(0))
        g, blue, _ = battlefield((self.audacious,'tide'),('tide',))
        carrier, target = blue[self.audacious], blue['tide']
        carrier.hp-=2
        target.hp-=2
        repair=button(carrier,'PBAB210','air_repair')
        launch=button(carrier,'PBAB210','squadron')
        carrier.equipment.charges[launch]=1
        legal=g.legal_actions(0)
        self.assertIn(action(carrier,repair,target),legal)
        self.assertNotIn(action(carrier,repair,carrier),legal)
        self.assertNotIn(action(carrier,repair,'flagship'),legal)
        g.apply(0,action(carrier,repair,target))
        self.assertEqual((target.hp,carrier.hp,carrier.equipment.charges[launch]),
                         (target.spec.hp,carrier.spec.hp-2,1))
        g, blue, _ = battlefield((self.richthofen,'tide'),('tide',))
        carrier, target = blue[self.richthofen],blue['tide']
        cleanse=button(carrier,'PGAB902','air_dcp')
        carrier.mined, target.mined, target.equipment.pinged = True,True,True
        self.assertNotIn(action(carrier,cleanse,carrier),g.legal_actions(0))
        g.apply(0,action(carrier,cleanse,target))
        self.assertFalse(target.mined or target.equipment.pinged)
        self.assertTrue(carrier.mined)

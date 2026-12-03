import unittest

from test_duel_equipment import battlefield
from wows_training.duel_engine import CATALOG, DuelGame, _Card
from wows_training.duel_fleet_catalog import HULLS
from wows_training import duel_signatures


def enter_ship(key, uid):
    spec = CATALOG[key]
    return _Card(uid, spec, spec.hp, ready=True)


class RosterRulesTests(unittest.TestCase):
    def signature_case(self, key):
        """Prepare a public 1–3 ship situation satisfying the printed precondition."""
        g = DuelGame(seed=42)
        for _ in range(2):
            g.apply(g.actor, {'type':'mulligan', 'cards':[]})
        p, enemy = g._players
        ship = enter_ship(key, 'own')
        ally = enter_ship('reef', 'support')
        ally.hp -= 1
        p.board = [ship, ally]
        visible, fogged, extra = [enter_ship(k, str(i)) for i,k in enumerate(('tide', 'dusk', 'reef'))]
        visible.guard = True
        fogged.equipment.smoke = 'smoke'
        enemy.board = [visible, fogged, extra]
        enemy.reserve = 1
        p.hp, p.energy = 12, 7
        s = HULLS[key]['signature']
        condition, effect = s['condition'], s['effect']
        if effect == 'reveal':
            fogged.equipment.directly_detected = True
        if condition == 'air_smoke':
            cmd = next(a for a in g.legal_actions(0) if a['type']=='ability' and a['card']==ship.uid
                       and a['ability'].endswith('_air_smoke') and a.get('target')==ally.uid)
            g.apply(0, cmd)
        if condition == 'alone':
            p.board = [ship]
        if condition == 'wounded' or (condition == 'alone' and effect == 'mend'):
            ship.hp -= 1
        if condition == 'exposed':
            visible.guard = False
        if condition == 'spent':
            ship.attacked, ship.ready = True, False
        if condition == 'rear':
            p.board.reverse()
        if effect == 'resupply':
            finite = [a for a in ship.view()['abilities'] if a['scope'] == 'hull'
                      and a['key'] != 'signature' and a.get('charges') and not a.get('reusable')]
            if finite:
                ship.equipment.charges[finite[0]['key']] -= 1
        return g, p, enemy, ship

    def test_each_authored_signature_has_a_legal_use_and_changes_its_printed_target(self):
        covered = set()
        for key, hull in HULLS.items():
            if key != hull['base_key']:
                continue
            s = hull['signature']
            effect, amount = s['effect'], s['amount']
            with self.subTest(ship=hull['name'], signature=s['name'], condition=s['condition'], effect=effect):
                g,p,enemy,ship = self.signature_case(key)
                options = [a for a in g.legal_actions(0) if a.get('ability') == 'signature' and a['card']==ship.uid]
                if key == 'ship_4277122768':
                    # The old Hakuryu has no finite-use hull equipment for its printed resupply skill.
                    self.assertEqual(effect, 'resupply')
                    self.assertFalse(options)
                    continue
                self.assertTrue(options)
                action = options[0]
                target = next((u for u in p.board + enemy.board if u.uid == action.get('target')), None)
                hp = target.hp if target else None
                hand = len(p.hand)
                energy = p.energy
                gear = dict(ship.equipment.charges)
                g.apply(0, action)
                self.assertEqual(ship.equipment.charges['signature'], 0)
                self.assertEqual(p.energy, energy - s['cost'])
                self.assertNotIn(action, g.legal_actions(0))
                self.assertTrue(any(e.get('ability') == 'signature' and s['name'] in e['text']
                                    for e in g.view(0)['events']))
                if effect in ('strike','strip','reveal'):
                    self.assertEqual(target.hp, max(0, hp-amount))
                    if effect == 'reveal':
                        self.assertFalse(target.equipment.smoke)
                    if effect == 'strip':
                        self.assertFalse(target.guard)
                elif effect == 'flank':
                    self.assertEqual(enemy.hp, 18-amount)
                elif effect == 'mend':
                    self.assertEqual(target.hp, min(hp+amount, target.spec.hp))
                elif effect == 'supply':
                    self.assertEqual(p.hp, 12+amount)
                elif effect == 'salvage':
                    self.assertEqual(len(p.hand), hand+1)
                elif effect == 'screening':
                    self.assertTrue(target.equipment.hydro)
                elif effect == 'ambush':
                    self.assertTrue(target.mined)
                elif effect == 'boost':
                    self.assertEqual(ship.attack, ship.spec.attack + amount)
                    g.apply(0, {'type':'end'})
                    self.assertEqual(ship.attack, ship.spec.attack)
                elif effect == 'disrupt':
                    self.assertTrue(all(n >= 2 for k,n in target.equipment.cooldowns.items() if k != 'signature'))
                    g.apply(0, {'type':'end'})
                    self.assertFalse(any(a.get('card') == target.uid and a.get('type') == 'ability' and
                                         a.get('ability') != 'signature' for a in g.legal_actions(1)))
                elif effect == 'veil':
                    self.assertTrue(target.equipment.hidden)
                    self.assertFalse(target.guard)
                elif effect == 'resupply':
                    self.assertTrue(any(ship.equipment.charges[k] == gear[k]+1 for k in gear if k != 'signature'))
                else:
                    self.fail(f'No effect coverage: {effect}')
                covered.add(effect)
        self.assertEqual(covered, {'strike','flank','mend','supply','salvage','reveal','screening','ambush',
                                   'boost','disrupt','veil','resupply','strip'})

    def test_harugumo_resupplies_only_a_spent_booster_and_preserves_tube_reload(self):
        game, blue, _ = battlefield(('foam',), ())
        ship = blue['foam']
        shot = dict(type='ability', card=ship.uid, ability='torpedo', lanes=[0])
        booster = dict(type='ability', card=ship.uid, ability='torpedo_reload')
        resupply = dict(type='ability', card=ship.uid, ability='signature')
        game.apply(0, dict(type='attack', card=ship.uid, target='flagship'))
        game.apply(0, shot)
        self.assertNotIn(resupply, game.legal_actions(0))
        game.apply(0, booster)
        game.apply(0, shot)
        remaining = ship.equipment.cooldowns['torpedo']
        game.apply(0, resupply)
        self.assertEqual(ship.equipment.cooldowns['torpedo'], remaining)
        self.assertEqual(ship.equipment.charges['torpedo_reload'], 1)
        self.assertNotIn(booster, game.legal_actions(0))

    def test_editions_inherit_rules_and_keep_distinct_deployment_id_and_art_identity(self):
        seen = 0
        for key, hull in HULLS.items():
            if key == hull['base_key']:
                continue
            with self.subTest(edition=hull['name']):
                copy = enter_ship(key, 'e')
                base = enter_ship(hull['base_key'], 'b')
                self.assertNotEqual(copy.spec.ship_id, base.spec.ship_id)
                self.assertNotEqual(copy.view()['ship_index'], base.view()['ship_index'])
                self.assertEqual((copy.spec.attack, copy.spec.hp, copy.spec.cost, copy.spec.text),
                                 (base.spec.attack, base.spec.hp, base.spec.cost, base.spec.text))
                keys = ('key','name','text','cost','charges','max_charges','scope','effect')
                for variant, original in zip(copy.view()['abilities'], base.view()['abilities'], strict=True):
                    self.assertEqual([variant.get(k) for k in keys], [original.get(k) for k in keys])
                    if variant.get('reload_seconds') != original.get('reload_seconds'):
                        from wows_training.duel_match import reload_turns
                        for fitted in (variant, original):
                            self.assertEqual(fitted['cooldown_turns'], reload_turns(fitted['reload_seconds']))
                    else:
                        self.assertEqual(variant['cooldown_turns'], original['cooldown_turns'])
                self.assertEqual(copy.view()['signature'], base.view()['signature'])
                self.assertEqual(copy.view()['traits'], base.view()['traits'])
                seen += 1
        self.assertGreater(seen, 0)

    def test_all_prerequisites_respond_to_public_state(self):
        g,p,enemy,ship = self.signature_case(next(k for k,v in HULLS.items() if v['base_key']==k and v['signature']['effect']=='strike'))
        p.board = [ship]
        enemy.board = []
        enemy.reserve = 0
        ship.attacked = False
        ship.hp = ship.spec.hp
        for condition in ('formation','outnumbered','wounded','screen','reserve','hidden','spent'):
            self.assertFalse(duel_signatures.qualifies(condition, ship, p, enemy), condition)
        for condition in ('always','alone','fresh','exposed','vanguard','rear'):
            self.assertTrue(duel_signatures.qualifies(condition, ship, p, enemy), condition)

    def test_deep_submarine_hydro_range_and_antisubmarine_followup(self):
        g, p, enemy, _ = self.signature_case('tide')
        sub = enter_ship(next(k for k,h in HULLS.items() if {'sonar_ping','hydrophone'} <= set(h['abilities'])), 'sub')
        escort, distant = enter_ship('reef', 'near'), enter_ship('meridian', 'far')
        asw = enter_ship(next(k for k,h in HULLS.items() if 'asw' in h['abilities']), 'asw')
        p.board, enemy.board = [sub], [escort, distant, asw]
        sub.lane = 0
        for lane, ship in enumerate(enemy.board):
            ship.lane = lane

        def use(c, key, target=None):
            return dict(type='ability', card=c.uid, ability=key, **({'target': target.uid} if target else {}))

        g.apply(0, use(sub, 'dive'))
        self.assertNotIn(use(sub, 'sonar_ping', distant), g.legal_actions(0))
        torpedo = dict(type='ability',card=sub.uid,ability='torpedo',lanes=[1])
        self.assertNotIn(torpedo, g.legal_actions(0))
        g.apply(0, use(sub, 'hydrophone'))
        g.apply(0, use(sub, 'sonar_ping', distant))
        g.apply(0, torpedo)
        self.assertEqual(distant.hp, distant.spec.hp)
        g.apply(0, {'type':'end'})
        enemy.energy = 7
        self.assertNotIn(use(asw, 'asw', sub), g.legal_actions(1))
        self.assertNotIn(use(distant, 'hydro', sub), g.legal_actions(1))
        g.apply(1, use(escort, 'hydro'))
        self.assertEqual(sub.equipment.depth, 'deep')
        self.assertTrue(sub.equipment.detected)
        self.assertFalse(sub.equipment.air_target)
        self.assertFalse(any(a['type'] == 'attack' and a['target'] == 'sub' for a in g.legal_actions(1)))
        g.apply(1, dict(type='reposition', card=asw.uid, lane=0))
        self.assertFalse(sub.equipment.detected)
        self.assertNotIn(use(asw, 'asw', sub), g.legal_actions(1))
        self.assertEqual((sub.hp, sub.equipment.depth), (sub.spec.hp, 'deep'))
        g.apply(1, {'type':'end'})
        self.assertEqual((sub.equipment.depth, sub.equipment.detected), ('surface', False))
        while g._torpedo_waves:
            g.apply(g.actor, {'type':'end'})
        self.assertEqual(distant.hp, distant.spec.hp - 2)  # One point from the round and one from the ping.

    def test_periscope_detection_opens_gunfire_but_not_retaliation_radar_or_capture(self):
        from wows_training.duel_conquest import ConquestGame
        from wows_training import duel_equipment
        g, p, enemy, _ = self.signature_case('tide')
        sub = enter_ship(next(k for k,h in HULLS.items() if 'sonar_ping' in h['abilities']), 'sub')
        surface, escort, radar = enter_ship('tide','surface'), enter_ship('meridian','hydro'), enter_ship('reef','radar')
        p.board, enemy.board = [surface,sub], [radar,escort]
        g.apply(0, dict(type='ability',card=surface.uid,ability='smoke',target=surface.uid))
        g.apply(0, dict(type='reposition',card=sub.uid,lane=0))
        g.apply(0, dict(type='ability',card=sub.uid,ability='periscope'))
        self.assertFalse(any(a['type']=='attack' and a['card']==sub.uid for a in g.legal_actions(0)))
        self.assertTrue(any(a.get('ability')=='sonar_ping' and a['card']==sub.uid for a in g.legal_actions(0)))
        g.apply(0, {'type':'end'})
        enemy.energy = 7
        locks = [a.get('target') for a in g.legal_actions(1) if a.get('ability') == 'radar']
        self.assertEqual(locks, [None])
        g.apply(1, dict(type='ability', card=radar.uid, ability='radar'))
        self.assertFalse(sub.equipment.air_target)
        g.apply(1, dict(type='ability',card=escort.uid,ability='hydro'))
        g.apply(1, dict(type='reposition',card=escort.uid,lane=0))
        self.assertTrue(sub.equipment.air_target)
        self.assertFalse(sub.equipment.hidden)
        self.assertIn('sub_detected', [s['key'] for s in sub.view()['statuses']])
        self.assertFalse(duel_equipment.can_guard(sub))
        self.assertFalse(ConquestGame.eligible(sub))
        hp = radar.hp
        attack = dict(type='attack', card=radar.uid, target=sub.uid, shell='AP')
        self.assertIn(attack, g.legal_actions(1))
        g.apply(1, attack)
        self.assertEqual(radar.hp, hp)

    def test_hydrophone_gives_bearings_and_surveillance_finds_deep_targets_across_slots(self):
        g, p, enemy, _ = self.signature_case('tide')
        key = next(k for k,h in HULLS.items() if {'hydrophone','sub_surveillance','torpedo'} <= set(h['abilities']))
        shallow, deep, hunter = (enter_ship(key, uid) for uid in ('scope','deep','hunter'))
        hunter.equipment.opening_wait.clear()  # Mid-battle surveillance.
        carrier = enter_ship(next(k for k,h in HULLS.items() if 'squadron' in h['abilities']), 'carrier')
        p.board, enemy.board = [shallow,deep], [hunter,carrier]

        def action(c, key, target=None):
            return dict(type='ability', card=c.uid, ability=key, **({'target': target.uid} if target else {}))

        g.apply(0, action(shallow, 'periscope'))
        g.apply(0, action(deep, 'dive'))
        g.apply(0, {'type':'end'})
        enemy.energy = 7
        g.apply(1, action(hunter, 'hydrophone'))
        self.assertTrue(shallow.equipment.contact)
        self.assertFalse(deep.equipment.contact)
        self.assertTrue(shallow.equipment.hidden)
        self.assertNotIn(action(carrier, 'squadron', shallow), g.legal_actions(1))
        self.assertIn(action(hunter,'sonar_ping',shallow), g.legal_actions(1))
        self.assertNotIn(action(hunter,'sonar_ping',deep), g.legal_actions(1))
        g.apply(1, action(hunter,'sub_surveillance'))
        self.assertTrue(all(s.equipment.detected for s in (shallow,deep)))
        self.assertFalse(shallow.equipment.hidden)
        self.assertTrue(deep.equipment.hidden)
        self.assertIn(action(carrier, 'squadron', shallow), g.legal_actions(1))
        self.assertNotIn(action(carrier, 'squadron', deep), g.legal_actions(1))
        self.assertNotIn(action(hunter,'sonar_ping',deep), g.legal_actions(1))
        g.apply(1, action(hunter, 'periscope'))
        g.apply(1, dict(type='ability',card=hunter.uid,ability='torpedo',lanes=[1]))
        self.assertEqual(g._torpedo_waves[0].deep_lanes, (1,))
        g.apply(1, {'type':'end'})
        self.assertFalse(any(s.equipment.detected or s.equipment.contact or s.equipment.submerged for s in (shallow,deep)))
        while g._torpedo_waves:
            g.apply(g.actor, {'type':'end'})
        self.assertEqual(deep.hp, deep.spec.hp-1)

    def test_deep_surface_fire_requires_an_available_track(self):
        g, p, enemy, _ = self.signature_case('tide')
        sub = enter_ship(next(k for k,h in HULLS.items() if 'sonar_ping' in h['abilities']), 'sub')
        spotter, victim = enter_ship('reef', 'spotter'), enter_ship('tide', 'victim')
        p.board, enemy.board = [sub,spotter], [victim]
        torpedo = dict(type='ability',card=sub.uid,ability='torpedo',lanes=[0])
        ping = dict(type='ability',card=sub.uid,ability='sonar_ping',target=victim.uid)
        g.apply(0, dict(type='ability',card=sub.uid,ability='dive'))
        self.assertIn(torpedo, g.legal_actions(0))
        self.assertIn(ping, g.legal_actions(0))
        victim.equipment.smoke = 'smoke'
        self.assertNotIn(torpedo, g.legal_actions(0))
        self.assertNotIn(ping, g.legal_actions(0))
        p.board.remove(spotter)
        victim.equipment.pinged = True
        self.assertIn(torpedo, g.legal_actions(0))
        g.apply(0, torpedo)
        while g._torpedo_waves:
            g.apply(g.actor, {'type':'end'})
        self.assertEqual(victim.hp, victim.spec.hp-2)

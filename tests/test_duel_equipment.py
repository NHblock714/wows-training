import unittest

from wows_training.duel_engine import DuelGame, SHIP_KEYS
from wows_training import duel_recovery as recovery
from wows_training import duel_torpedoes


def battlefield(blue, red, *, achievements=None):
    def lineup(keys):
        return tuple(dict.fromkeys((*keys, *SHIP_KEYS)))[:6]
    g = DuelGame(seed=3781, lineups=(lineup(blue), lineup(red)), achievements=achievements)
    for _ in range(2):
        g.apply(g.actor, dict(type='mulligan', cards=[]))
    fleets = []
    for p, keys in zip(g._players, (blue, red)):
        units = {}
        for key in keys:
            card = next(c for c in p.deck + p.hand if c.spec.key == key)
            (p.deck if card in p.deck else p.hand).remove(card)
            duel_torpedoes.deploy(p, card)
            card.ready = True
            units[key] = card
        fleets.append(units)
    g._players[0].energy = g._players[0].max_energy = 7
    return g, *fleets


def ability(g, ship, key, target=None):
    command = dict(type='ability', card=ship.uid, ability=key)
    if key == 'torpedo':
        command['lanes'] = [target.lane]
    elif target is not None:
        command['target'] = target if isinstance(target, str) else target.uid
    g.apply(g.actor, command)


def next_side(g, guard=None):
    command = dict(type='end')
    if guard:
        command['guard'] = guard.uid
    g.apply(g.actor, command)


def attack(g, ship, target):
    g.apply(g.actor, dict(type='attack',card=ship.uid,target=target if isinstance(target,str) else target.uid))


def end_before_impact(g, target_seat):
    """Advance to the defender's last action turn before the next salvo lands."""
    wave = next(wave for wave in g._torpedo_waves if wave.owner != target_seat)
    while g.actor != target_seat or g._players[target_seat].turns != wave.due:
        next_side(g)


class EquipmentTests(unittest.TestCase):
    def test_blind_torpedo_spreads_give_identical_remote_views_until_hydro(self):
        from copy import deepcopy
        game, blue, red = battlefield(('dusk',), ('meridian',))
        other = deepcopy(game)
        for table, lanes in ((game, [0]), (other, [1, 2])):
            table.apply(0, dict(type='ability', card=blue['dusk'].uid, ability='torpedo', lanes=lanes))
        self.assertNotEqual(game.view(0)['torpedo_waves'], other.view(0)['torpedo_waves'])
        for seat in (None, 1):
            self.assertEqual(game.view(seat), other.view(seat))
            self.assertEqual(game.view(seat)['torpedo_waves'], [])
        for table, lanes in ((game, [0]), (other, [1, 2])):
            next_side(table)
            table.apply(1, dict(type='ability', card=red['meridian'].uid, ability='hydro'))
            visible = table.view(1)['torpedo_waves']
            self.assertEqual([row['lanes'] for row in visible], [[0]] if 0 in lanes else [])

    def test_predicted_empty_lane_hits_later_arrival_and_does_not_leak_before_hydro(self):
        g, blue, red = battlefield(('dusk',),('meridian',))
        attacker, defender = blue['dusk'], red['meridian']
        launch = dict(type='ability', card=attacker.uid, ability='torpedo', lanes=[2])
        revision = g.revision
        with self.assertRaises(ValueError):
            g.apply(0, dict(launch, lanes=[False]))
        self.assertEqual(g.revision, revision)
        g.apply(0, launch)
        self.assertEqual(g.view(0)['torpedo_waves'][0]['lanes'], [2])
        hostile_view = g.view(1)
        self.assertEqual(hostile_view['torpedo_waves'], [])
        self.assertEqual(g.view(None)['torpedo_waves'], [])
        self.assertFalse(any(event['type']=='torpedo_launch' for event in hostile_view['events']))
        torpedo_gear = next(gear for gear in hostile_view['players'][0]['board'][0]['abilities'] if gear['key']=='torpedo')
        self.assertTrue(torpedo_gear['hidden_state'])
        self.assertTrue({'charges', 'cooldown', 'arrival_turns', 'max_lanes'}.isdisjoint(torpedo_gear))
        g._hit(1, 0, attacker, attacker.hp, source='test')
        g._sweep()
        end_before_impact(g, 1)
        # The empty slot fills after launch; the projectile still resolves after its source sinks.
        g.apply(1, dict(type='reposition', card=defender.uid, lane=2))
        self.assertNotIn(dict(type='reposition', card=defender.uid, lane=1), g.legal_actions(1))
        self.assertEqual(g.view(1)['players'][1]['board'][0]['lane'], 2)
        next_side(g)
        self.assertEqual(defender.hp, defender.spec.hp-3)
        hit = next(e for e in g.view(1)['events'] if e['type']=='hit' and e.get('wave_id'))
        self.assertEqual((hit['lane'], hit['impact'], hit['card']), (2, 'torpedo', attacker.uid))
        self.assertFalse(any(e['type']=='torpedo_arrival' for e in g.view(1)['events']))

    def test_warned_target_can_move_away_and_slots_do_not_collapse(self):
        g, blue, red = battlefield(('dusk',),('meridian','cape','dawn'))
        attacker, target = blue['dusk'], red['meridian']
        ability(g, attacker, 'torpedo', target)
        end_before_impact(g, 1)
        self.assertEqual(g.view(1)['torpedo_waves'], [])
        # Clearance of the middle slot must not shift the right-hand warship's occupied lane.
        casualty = red['cape']
        g._hit(0, 1, casualty, casualty.hp, source='test')
        g._sweep()
        self.assertEqual([c['lane'] for c in g.view(1)['players'][1]['board']], [0,2])
        ability(g, target, 'hydro')
        revealed = g.view(1)['torpedo_waves'][0]
        self.assertEqual((revealed['lanes'], revealed['eta']), ([0], 1))
        g.apply(1, dict(type='reposition', card=target.uid, lane=1))
        next_side(g)
        self.assertEqual(target.hp, target.spec.hp)
        self.assertTrue(any(event['type']=='torpedo_miss' for event in g.view(1)['events']))

    def test_deepwater_stock_resolves_immunity_at_arrival(self):
        from wows_training.duel_engine import CATALOG
        stock = duel_torpedoes._native_profiles()
        key = next(k for k,spec in CATALOG.items() if spec.ship_id in stock and
                   'DD' in stock[spec.ship_id].get('excluded_target_classes', ()) and
                   stock[spec.ship_id]['salvo_tubes'] >= 6)
        g, blue, red = battlefield((key,),('tide','dawn'))
        launcher = blue[key]
        g.apply(0, dict(type='ability', card=launcher.uid, ability='torpedo', lanes=[0,1]))
        end_before_impact(g, 1)
        next_side(g)
        self.assertEqual(red['tide'].hp, red['tide'].spec.hp)
        self.assertEqual(red['dawn'].hp, red['dawn'].spec.hp-2)

    def test_standard_and_heavy_torpedoes_fire_three_paid_salvos_on_native_reload(self):
        for key, interval, damage in (('tide', 6, 3), ('dusk', 8, 3)):
            with self.subTest(ship=key):
                game, blue, _ = battlefield((key,), ())
                ship = blue[key]
                shot = dict(type='ability', card=ship.uid, ability='torpedo', lanes=[0])
                gear = next(a for a in ship.view()['abilities'] if a['key'] == 'torpedo')
                self.assertTrue(gear['unlimited'])
                self.assertEqual((gear['charges'], gear['max_charges']), (None, None))
                self.assertEqual((gear['cooldown_turns'], gear['damage_by_width'][0]), (interval, damage))
                for salvo in range(3):
                    self.assertIn(shot, game.legal_actions(0))
                    command = game._players[0].energy
                    game.apply(0, shot)
                    self.assertEqual(game._players[0].energy, command - gear['cost'])
                    self.assertEqual(len(game.view(0)['torpedo_waves']), 1)
                    self.assertEqual(game.view(1)['torpedo_waves'], [])
                    revision = game.revision
                    with self.assertRaises(ValueError):
                        game.apply(0, shot)
                    self.assertEqual(game.revision, revision)
                    if salvo < 2:
                        for remaining in range(interval, 0, -1):
                            self.assertEqual(ship.equipment.cooldowns['torpedo'], remaining)
                            self.assertNotIn(shot, game.legal_actions(0))
                            next_side(game)

    def test_heavy_torpedo_hit_is_reduced_by_two_under_hydro(self):
        g, blue, red = battlefield(('meridian',),('dusk',))
        defender=blue['meridian']
        ability(g,defender,'hydro')
        next_side(g)
        heavy=red['dusk']
        ability(g,heavy,'torpedo',defender)
        self.assertEqual(defender.hp,defender.spec.hp)
        end_before_impact(g, 0)
        self.assertGreater(defender.equipment.sensor_ticks['hydro'], 0)
        next_side(g)
        self.assertEqual(defender.hp,defender.spec.hp-1)

    def test_yamato_pierces_only_active_main_gun_hits_and_obeys_smoke(self):
        g, blue, red = battlefield(('dawn',),('solstice',))
        shooter=blue['dawn']; defender=red['solstice']
        defender.lane = 1  # Both sides must penetrate here to exercise the active-only piercing trait.
        attack(g,shooter,defender)
        self.assertEqual((shooter.hp,defender.hp),(0,2))
        self.assertTrue(any(e.get('key')=='piercing' for e in g.view(None)['events']))
        g, blue, red = battlefield(('solstice',),('dawn',))
        red['dawn'].lane = 1
        attack(g,blue['solstice'],red['dawn'])
        self.assertEqual((blue['solstice'].hp,red['dawn'].hp),(3,2))
        g, blue, red = battlefield(('daring',),('dawn',))
        ability(g,blue['daring'],'short_smoke')
        trap=next(c for c in g._players[0].deck+g._players[0].hand if c.spec.key=='smoke')
        (g._players[0].deck if trap in g._players[0].deck else g._players[0].hand).remove(trap)
        g._players[0].trap=trap
        next_side(g)
        blue['daring'].equipment.radar_designated = True
        attack(g,red['dawn'],blue['daring'])
        g.apply(0,dict(type='react'))
        # The smoke reaction absorbs the capped large-AP hit against a destroyer.
        self.assertEqual(blue['daring'].hp, blue['daring'].spec.hp)
        shot = next(e for e in g._events if e['type']=='hit' and e.get('target')==blue['daring'].uid)
        self.assertEqual((shot['armor_outcome'],shot['amount']), ('overpen',0))

    def test_normal_smoke_is_laid_at_own_station_and_light_guns_preserve_it(self):
        g, blue, red = battlefield(('tide', 'cape'), ('reef', 'dusk'))
        with self.assertRaises(ValueError):
            ability(g, blue['tide'], 'smoke', blue['cape'])
        ability(g, blue['tide'], 'smoke', blue['tide'])
        self.assertTrue(blue['tide'].equipment.hidden)
        attack(g, blue['tide'], 'flagship')
        self.assertTrue(blue['tide'].equipment.hidden)
        self.assertTrue(g.view(1)['players'][0]['board'][0]['hidden'])
        self.assertEqual(len(g.view(0)['smoke_zones']),1)

        g, blue, red = battlefield(('tide', 'cape'), ('reef', 'dusk'))
        ability(g, blue['tide'], 'smoke', blue['tide'])
        g.apply(0,dict(type='reposition',card=blue['cape'].uid,lane=0))
        self.assertFalse(blue['tide'].equipment.hidden)
        self.assertTrue(blue['cape'].equipment.hidden)
        self.assertNotIn(dict(type='end', guard=blue['cape'].uid),g.legal_actions(0))
        next_side(g)
        illegal = dict(type='attack',card=red['reef'].uid,target=blue['cape'].uid,shell='AP')
        self.assertNotIn(illegal,g.legal_actions(1))
        revision = g.revision
        with self.assertRaises(ValueError):
            g.apply(1,illegal)
        self.assertEqual(g.revision,revision)
        ability(g, red['reef'], 'radar')
        self.assertIn(illegal,g.legal_actions(1))
        self.assertEqual(red['reef'].equipment.charges['radar'],2)
        self.assertEqual(red['reef'].equipment.cooldowns['radar'],3)

    def test_fuel_smoke_maintains_firing_and_hydro_can_expose_the_ship(self):
        g, blue, red = battlefield(('estuary',),('meridian',))
        blue['estuary'].lane = 1
        ability(g,blue['estuary'],'fuel_smoke')
        attack(g,blue['estuary'],'flagship')
        self.assertTrue(blue['estuary'].equipment.hidden)
        next_side(g)
        ability(g,red['meridian'],'hydro')
        self.assertTrue(blue['estuary'].equipment.hidden)
        g.apply(1, dict(type='reposition', card=red['meridian'].uid, lane=1))
        self.assertFalse(blue['estuary'].equipment.hidden)
        attack(g,red['meridian'],blue['estuary'])
        self.assertTrue(any(e['type']=='hit' and e['target']==blue['estuary'].uid for e in g.view(None)['events']))

    def test_creeping_smoke_follows_only_the_emitter_for_its_fitted_duration(self):
        g, blue, red = battlefield(('vampire','tide','dawn'),('tide',))
        red['tide'].lane = 1
        v = blue['vampire']
        with self.assertRaises(ValueError):
            ability(g,v,'creeping_smoke',blue['dawn'])
        with self.assertRaises(ValueError):
            ability(g,v,'creeping_smoke',blue['tide'])
        ability(g,v,'creeping_smoke')
        duration=v.view()['smoke_cover']['remaining_s']
        self.assertTrue(v.view()['ready'])
        self.assertTrue(blue['tide'].view()['ready'])
        next_side(g)
        targets = [a['target'] for a in g.legal_actions(1) if a['type']=='attack']
        self.assertEqual(set(targets),{blue['tide'].uid,blue['dawn'].uid,'flagship'})
        next_side(g)
        self.assertTrue(v.equipment.hidden)
        self.assertEqual(v.view()['smoke_cover']['remaining_s'],duration-40)
        while v.equipment.hidden:
            next_side(g)
        self.assertTrue(v.view()['ready'])

    def test_short_smoke_hides_ship_and_reduces_first_detected_hit(self):
        g, blue, red = battlefield(('daring',),('tide','dawn'))
        c = blue['daring']
        c.lane = 1
        ability(g,c,'short_smoke')
        self.assertNotIn(dict(type='end', guard=c.uid), g.legal_actions(0))
        next_side(g)
        self.assertTrue(c.equipment.hidden)
        self.assertFalse(any(a.get('target')==c.uid and a['type']=='attack' for a in g.legal_actions(1)))
        c.equipment.radar_designated = True
        attack(g,red['tide'],c)
        self.assertEqual((c.hp,c.equipment.smoke),(2,''))
        self.assertFalse(c.guard)
        attack(g,red['dawn'],c)
        self.assertNotIn(c,g._players[0].board)

    def test_booster_requires_reloading_tubes_and_spends_its_only_charge(self):
        g, blue, red = battlefield(('meridian',),('foam',))
        target = blue['meridian']
        target.mined=True
        ability(g,target,'hydro')
        self.assertFalse(target.mined)
        next_side(g)
        g._players[1].energy=7
        gun = red['foam']
        booster = dict(type='ability', card=gun.uid, ability='torpedo_reload')
        self.assertNotIn(booster, g.legal_actions(1))
        ability(g,gun,'torpedo',target)
        self.assertEqual(target.hp,target.spec.hp)
        with self.assertRaises(ValueError):
            ability(g,gun,'torpedo',target)
        max_lanes = duel_torpedoes.profile(gun)['max_lanes']
        ability(g,gun,'torpedo_reload')
        self.assertEqual(gun.equipment.cooldowns['torpedo'], 0)
        spent = next(a for a in gun.view()['abilities'] if a['key'] == 'torpedo_reload')
        self.assertEqual((spent['charges'], spent['max_charges']), (0, 1))
        for seat in (0, None):
            concealed = [a for a in g.view(seat)['players'][1]['board'][0]['abilities']
                         if a['key'] in ('torpedo', 'torpedo_reload')]
            self.assertEqual(len(concealed), 2)
            for a in concealed:
                self.assertTrue(a['hidden_state'])
                self.assertTrue({'charges', 'max_charges', 'cooldown', 'reload_spread', 'aim_lanes'}.isdisjoint(a))
            self.assertFalse(any(e.get('ability') == 'torpedo_reload' for e in g.view(seat)['events']))
        self.assertEqual(duel_torpedoes.profile(gun)['max_lanes'],min(3,max_lanes+1))
        ability(g,gun,'torpedo',target)
        self.assertEqual(g._players[1].energy,4)
        self.assertFalse(gun.equipment.reload_spread)
        end_before_impact(g, 0)
        self.assertGreater(target.equipment.sensor_ticks['hydro'], 0)
        next_side(g)
        self.assertFalse(target.equipment.hydro)
        self.assertEqual(target.hp,target.spec.hp-4)  # Two 23,767-damage rounds; hydro absorbs two points once.
        self.assertGreater(gun.equipment.cooldowns['torpedo'], 0)
        self.assertEqual(gun.equipment.cooldowns['torpedo_reload'], 0)
        self.assertNotIn(booster, g.legal_actions(1))

    def test_main_gun_reload_engine_boost_and_ship_armor(self):
        g, blue, red = battlefield(('wake',),('dawn',))
        u = blue['wake']; b = red['dawn']
        b.lane = 1
        u.ready=False
        ability(g,u,'engine_boost')
        self.assertTrue(u.ready)
        self.assertNotIn(dict(type='end',guard=u.uid),g.legal_actions(0))
        attack(g,u,'flagship')
        ability(g,u,'gun_reload')
        attack(g,u,b)
        self.assertEqual(b.hp,b.spec.hp-(u.spec.attack-1))
        self.assertFalse(u.ready)
        self.assertTrue(any(e['type']=='trait' and e['key']=='armor' for e in g.view(None)['events']))

    def test_secondary_asw_and_sonar_ping_remain_available_after_the_second_use(self):
        midway, balao, u2501 = 'ship_4179605488', 'ship_4074158064', 'ship_4074157872'
        for source, weapon, targets in (
            ('battery', 'secondary', ('dawn', 'dawn', 'dawn')),
            (midway, 'asw', (balao, balao, u2501)),
            (balao, 'sonar_ping', ('tide', 'dusk', 'dawn')),
        ):
            with self.subTest(weapon=weapon):
                game, blue, red = battlefield((source,), tuple(dict.fromkeys(targets)))
                ship = blue[source]
                gear = next(a for a in ship.view()['abilities'] if a['key'] == weapon)
                self.assertTrue(gear['unlimited'])
                self.assertEqual((gear['charges'], gear['max_charges']), (None, None))
                self.assertEqual(gear['cooldown_unit'], 'action_turn')
                self.assertGreater(gear['reload_seconds'], 0)
                for salvo, target_key in enumerate(targets):
                    target = red[target_key]
                    shot = dict(type='ability', card=ship.uid, ability=weapon, target=target.uid)
                    before = target.hp
                    game.apply(0, shot)
                    if weapon == 'sonar_ping':
                        self.assertTrue(target.equipment.pinged)
                    else:
                        self.assertEqual(target.hp, before - (2 if weapon == 'asw' else 1))
                    self.assertFalse(any(a.get('ability') == weapon for a in game.legal_actions(0)))
                    self.assertEqual(ship.equipment.cooldowns[weapon], gear['reload_turns'])
                    next_side(game)
                    self.assertEqual(ship.equipment.cooldowns[weapon], gear['reload_turns'] - 1)
                    if weapon == 'asw' and salvo == 1:
                        game.apply(1, dict(type='reposition', card=red[u2501].uid, lane=0))
                    next_side(game)

    def test_air_group_and_secondary_distinguish_armor_and_screen(self):
        g, blue, red = battlefield(('flight','battery'),('dawn','dusk'))
        b = red['dawn']; b.guard=True; b.lane=1
        with self.assertRaises(ValueError):
            ability(g,blue['flight'],'flight','flagship')
        ability(g,blue['battery'],'secondary',b)
        self.assertEqual(b.hp,b.spec.hp-2)
        self.assertEqual(g.view(0)['events'][-1]['impact'], 'secondary')
        red['dusk'].equipment.smoke='smoke'
        self.assertFalse(any(a.get('target')==red['dusk'].uid for a in g.legal_actions(0)))
        red['dusk'].equipment.directly_detected = True
        ability(g,blue['flight'],'flight',red['dusk'])
        self.assertEqual((red['dusk'].hp,red['dusk'].equipment.smoke), (red['dusk'].spec.hp-2,''))
        next_side(g)
        before = b.hp
        expected = recovery.repair_amount(b, native=True)
        ability(g,b,'repair_party')
        self.assertEqual(b.hp, before+expected)
        self.assertGreater(b.injuries.pending, 0)

    def test_burst_uses_native_full_reload(self):
        g, blue, red = battlefield(('burst',),('dawn',))
        c=blue['burst']
        ability(g,c,'burst')
        self.assertEqual(c.view()['attack'],c.spec.attack+2)
        ability(g,c,'burst')
        self.assertEqual((c.view()['attack'], c.equipment.reloading), (c.spec.attack, 0))
        ability(g,c,'burst')
        attack(g,c,'flagship')
        self.assertEqual(g._players[1].hp,18-(c.spec.attack+2))
        self.assertFalse(c.equipment.burst)
        self.assertEqual(c.equipment.reloading, 2)  # Castilla's 28.5-second full reload.
        next_side(g); next_side(g)
        self.assertTrue(c.view()['ready'])


if __name__ == '__main__':
    unittest.main()

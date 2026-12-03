import json
from collections import Counter
import unittest

from wows_training.duel_engine import (
    ACHIEVEMENT_KEYS, BOARD_LIMIT, CATALOG, DEFAULT_SHIPS, DuelGame, catalog, starter_deck,
)
from wows_training.duel_achievements import EFFECTS, RARITY_COLORS, card_key
from wows_training.f1_ratings.achievement_catalog import ACHIEVEMENT_COPY


def keep_hands(game):
    for _ in range(2):
        game.apply(game.actor, {'type': 'mulligan', 'cards': []})


def card_to(game, seat, key, zone='hand', ready=False):
    player = game._players[seat]
    for source in (player.hand, player.deck):
        for card in tuple(source):
            if card.spec.key == key:
                source.remove(card)
                if zone == 'trap':
                    player.trap = card
                else:
                    getattr(player, zone).append(card)
                card.ready = ready
                return card
    raise AssertionError(key)


def skirmish(honors=None):
    game = DuelGame(seed=9375, achievements=honors)
    keep_hands(game)
    p, enemy = game._players
    p.energy = p.max_energy = 5
    enemy.hp, enemy.reserve = 7, 1
    ship = card_to(game, 0, 'tide', 'board', ready=True)
    guard = card_to(game, 1, 'dusk', 'board')
    guard.guard = True
    guard.lane = 1  # Present the side, so the AP fixture exercises the response rather than ricocheting.
    return game, ship, guard


class DuelTests(unittest.TestCase):
    def test_conquest_flagship_requires_intelligence_and_only_disrupts_two_supplies(self):
        game = DuelGame(seed=29, first=0, battle_mode='conquest', config={})
        for seat in (0, 1):
            game.apply(seat, {'type':'mulligan','cards':[]})
        red = game._players[1]
        pursuit = card_to(game, 0, 'pursuit')
        strike = dict(type='play', card=pursuit.uid, target='flagship')
        self.assertNotIn(strike, game.legal_actions(0))
        game.conquest.captured[0].add(game.conquest.points[0]['name'])
        self.assertTrue(game.view(1)['players'][1]['flagship_exposed'])
        self.assertIn(strike, game.legal_actions(0))
        red.hp = 1
        game.apply(0, strike)
        state = game.view(1)['players'][1]
        self.assertEqual((game.phase, state['hp'], state['flagship_lost'], state['command_disruption_turns']),
                         ('main', 0, True, 2))
        self.assertFalse(any(a.get('target') == 'flagship' for a in game.legal_actions(0)))
        self.assertNotIn('flagship', {target for v in game.view(0)['attack_previews'].values() for target in v})
        for normal, penalty, remaining in ((8, 2, 1), (10, 2, 0), (11, 0, 0)):
            game.apply(0, {'type':'end'})
            state = game.view(1)['players'][1]
            self.assertEqual((state['energy'], state['command_penalty'], state['command_disruption_turns']),
                             (normal - penalty, penalty, remaining))
            self.assertFalse(any(a.get('guard') for a in game.legal_actions(1)))
            game.apply(1, {'type':'end'})
        self.assertEqual(sum(e.get('key')=='flagship_lost' for e in game.view(None)['events']), 1)

    def test_conquest_reinforcement_uses_one_regular_draw_and_empty_decks_do_not_sink_flagship(self):
        game = DuelGame(seed=10, first=0, battle_mode='conquest', config={})
        for seat in (0, 1):
            player = game._players[seat]
            game.apply(seat, dict(type='mulligan', cards=[c.uid for c in player.hand]))
            self.assertGreaterEqual(sum(c.spec.kind=='ship' for c in player.hand), 2)
        player = game._players[1]
        player.hand.clear()
        order = next(c for c in player.deck if c.spec.kind == 'order')
        player.deck.remove(order)
        player.deck.append(order)
        game.apply(0, {'type':'end'})
        self.assertEqual([c.spec.kind for c in player.hand], ['ship'])
        self.assertIs(player.deck[-1], order)
        player.deck.clear()
        hp = player.hp
        game.apply(1, {'type':'end'})
        game.apply(0, {'type':'end'})
        self.assertEqual((player.hp, player.fatigue), (hp, 0))

    def test_new_support_cards_draw_from_an_actual_deck_and_keep_hands_private(self):
        self.assertTrue({'watch_bill','relay_crew','crossfire','lifeboat'} <= {c.key for c in starter_deck()})
        game, ship, _ = skirmish()
        p = game._players[0]
        waybill = card_to(game, 0, 'watch_bill')
        expected = next(card for card in reversed(p.deck) if card.spec.kind in ('order','reaction'))
        game.apply(0, dict(type='play', card=waybill.uid))
        self.assertIn(expected, p.hand)
        self.assertNotIn(expected, p.deck)
        self.assertEqual(game.view(1)['players'][0]['hand'], [])
        self.assertNotIn(expected.uid, json.dumps(game.view(1)['events']))

        crew = card_to(game, 0, 'relay_crew')
        play = dict(type='play', card=crew.uid, target=ship.uid)
        self.assertNotIn(play, game.legal_actions(0))
        ship.equipment.reloading = 1
        ship.ready = False
        ship.attacked = True
        game.apply(0, play)
        self.assertEqual(ship.equipment.reloading, 0)
        self.assertFalse(ship.ready)
        for new_deployment in (True, False):
            game, ship, _ = skirmish()
            crew = card_to(game, 0, 'relay_crew')
            ship.equipment.reloading, ship.ready = 1, False
            if new_deployment:
                game._players[0].deployed_ship_ids.add(ship.spec.ship_id)
            game.apply(0, dict(type='play', card=crew.uid, target=ship.uid))
            self.assertEqual(ship.ready, not new_deployment)

    def test_crossfire_only_augments_an_eligible_counter(self):
        game, shooter, defender = skirmish()
        card_to(game, 1, 'crossfire', 'trap')
        plain = game._cannon_plan(0, shooter, defender, 'AP')
        self.assertEqual(game.view(0)['players'][1]['trap'], {'hidden':True})
        game.apply(0, dict(type='attack', card=shooter.uid, target=defender.uid, shell='AP'))
        self.assertIn(dict(type='react'), game.legal_actions(1))
        game.apply(1, dict(type='react'))
        shot = next(ev for ev in game.view(0)['events'] if ev.get('card') == defender.uid and ev['type'] == 'hit')
        self.assertEqual(shot['amount'], plain['retaliation'] + 2)
        game, shooter, defender = skirmish()
        trap = card_to(game, 1, 'crossfire', 'trap')
        defender.equipment.reloading = 2
        game.apply(0, dict(type='attack', card=shooter.uid, target=defender.uid, shell='AP'))
        self.assertIs(game._players[1].trap, trap)
        self.assertNotEqual(game.phase, 'reaction')

    def test_lifeboat_draws_one_for_a_survivor_or_two_for_a_sunk_target(self):
        for hp, quantity in ((8, 1), (1, 2)):
            with self.subTest(hp=hp):
                game, shooter, defender = skirmish()
                player = game._players[1]
                defender.hp = hp
                card_to(game, 1, 'lifeboat', 'trap')
                before = len(player.hand)
                game.apply(0, dict(type='attack', card=shooter.uid, target=defender.uid, shell='HE'))
                game.apply(1, dict(type='react'))
                self.assertEqual(len(player.hand), before + quantity)
                self.assertEqual(player.reserve, 0)
                self.assertEqual(game.view(0)['players'][1]['hand'], [])

    def test_account_achievement_catalog_is_complete_and_decks_can_have_no_unlocks(self):
        cards = {card['achievement_id']: card for card in catalog() if card['kind'] == 'achievement'}
        self.assertEqual(set(cards), set(ACHIEVEMENT_COPY))
        for identifier, (group, name, rarity, requirement, flavor) in ACHIEVEMENT_COPY.items():
            card = cards[identifier]
            self.assertEqual((card['key'], card['achievement_group'], card['name'], card['rarity'],
                              card['achievement_requirement'], card['achievement_flavor']),
                             (card_key(identifier), group, name, RARITY_COLORS[rarity], requirement, flavor))
        for honors, count in (([], 0), (['watch'], 1), (['watch', 'bulwark'], 2)):
            deck = starter_deck(achievements=honors)
            self.assertEqual(len(deck), 18)
            self.assertEqual(sum(card.kind == 'achievement' for card in deck), count)
        self.assertEqual(card_key('account_age'), 'achievement_account_age_10')

    def test_all_new_achievement_cards_have_legal_actions_and_resolve(self):
        first_cv = next(key for key, spec in CATALOG.items() if spec.ship_class == 'CV')
        first_ss = next(key for key, spec in CATALOG.items() if spec.ship_class == 'SS')
        own_fleet = ('tide', 'dawn', 'cape', 'dusk', first_cv, first_ss)
        for key, rule in EFFECTS.items():
            with self.subTest(key=key):
                game = DuelGame(seed=9375, achievements=((key,), ()), lineups=(own_fleet, DEFAULT_SHIPS))
                keep_hands(game)
                player = game._players[0]
                player.energy = 5
                primary = {'BB': 'dawn', 'CA': 'cape', 'CV': first_cv, 'SS': first_ss, 'CV_SS': first_ss}
                ship = card_to(game, 0, primary.get(rule.gate, 'tide'), 'board', ready=True)
                enemy = card_to(game, 1, 'dusk', 'board')
                if rule.gate == 'formation':
                    card_to(game, 0, 'cape', 'board', ready=True)
                if rule.gate == 'spent':
                    ship.attacked = True
                if rule.effect == 'last_stand':
                    card_to(game, 1, 'cape', 'board')
                if rule.gate.startswith('turn_'):
                    player.turns = int(rule.gate.split('_')[1])
                if rule.effect == 'revenge' or rule.gate == 'loss':
                    player.last_sink_turn = player.turns - 1
                if rule.gate == 'exact_four':
                    enemy.hp = 4
                honor = card_to(game, 0, key)
                if rule.effect == 'mend':
                    ship.hp -= 1
                if rule.effect == 'supply':
                    player.hp -= 1
                if rule.effect == 'reveal':
                    enemy.equipment.smoke = 'smoke'
                    enemy.equipment.directly_detected = True
                if rule.effect == 'flank':
                    enemy.guard = False
                action = next(a for a in game.legal_actions(0) if a.get('card') == honor.uid and a['type'] == 'play')
                original_hand = len(player.hand)
                available_hulls = sum(c.spec.kind == 'ship' and player.drawable(c) for c in player.deck)
                game.apply(0, action)
                self.assertEqual(player.energy, 5 - rule.cost)
                self.assertTrue(any(ev['type'] == 'order' and ev.get('key') == key and
                                    ev.get('achievement_effect') == rule.effect for ev in game.view(0)['events']))
                if rule.effect == 'rally':
                    self.assertEqual(ship.attack, ship.spec.attack + rule.amount)
                    game.apply(0, {'type': 'end'})
                    self.assertEqual(ship.attack, ship.spec.attack)
                if rule.effect == 'salvage':
                    self.assertEqual(len(player.hand), original_hand - 1 + rule.amount)
                if rule.effect == 'screen':
                    self.assertTrue(ship.equipment.air_cover)
                if rule.effect == 'reveal':
                    self.assertEqual(enemy.equipment.smoke, '')
                if rule.effect == 'veil':
                    self.assertTrue(ship.equipment.hidden)
                if rule.effect == 'tutor':
                    self.assertEqual(len(player.hand), original_hand - 1 + min(rule.amount, available_hulls))
                if rule.effect == 'burn':
                    before_tick = enemy.hp
                    game.apply(0, {'type': 'end'})
                    game.apply(1, {'type': 'end'})
                    self.assertEqual((enemy.hp, enemy.burn_turns), (before_tick - 1, rule.amount - 1))
                if rule.effect == 'airstrike':
                    self.assertTrue(any(ev.get('impact') == 'air' for ev in game.view(0)['events']))

    def test_template_identity_and_tier_weight_are_frozen_before_the_draw(self):
        public = catalog()
        from wows_training.duel_fleet_catalog import HULLS
        self.assertGreaterEqual(len(HULLS), 215)
        self.assertEqual(sum(c['kind'] == 'ship' and c['tier'] == 10 for c in public), len(HULLS))
        self.assertEqual(len(set(c['ship_id'] for c in public if c['kind'] == 'ship')), len(HULLS))
        cards = starter_deck()
        self.assertEqual(Counter(c.kind for c in cards), {'ship': 6, 'order': 6, 'reaction': 4, 'achievement': 2})

        self.assertEqual(sum(c.kind == 'ship' and c.cost <= 2 for c in cards), 4)
        loadout = {'cape': dict(ship_id='4074682192', name='马赛', rarity='红')}
        deck = starter_deck(loadout, ('mines', 'hero'))
        signed = [c for c in deck if c.key == 'cape']
        self.assertEqual([(c.cost, c.attack, c.hp) for c in signed], [(4, 5, 7)])
        self.assertEqual((CATALOG['cape'].attack, CATALOG['cape'].hp), (3, 4))
        with self.assertRaises(ValueError):
            starter_deck({'cape': dict(ship_id='1', name='马赛', rarity='红')})
        with self.assertRaises(ValueError):
            starter_deck(achievements=['hero', 'hero'])
        with self.assertRaises(ValueError):
            starter_deck(lineup=['wake']*6)
        extra = ['squall', 'foam', 'shoal', 'meridian', 'citadel', 'solstice']
        game = DuelGame(seed=1, lineups=(extra, DEFAULT_SHIPS))
        self.assertEqual(len(game._players[0].deck) + len(game._players[0].hand), 18)
        self.assertTrue(set(extra).issubset({c.spec.key for c in game._players[0].deck+game._players[0].hand}))

    def test_collection_ladder_and_discounted_deployment(self):
        ladder = ['premium_10_pct', 'premium_25_pct', 'premium_50_pct', 'premium_75_pct',
                  'premium_90_pct', 'premium_all']
        rules = [EFFECTS[card_key(identifier)] for identifier in ladder]
        self.assertEqual([(r.amount, r.cost, r.deployment_discount) for r in rules],
                         [(1, 1, 0), (1, 0, 0), (2, 1, 0), (2, 2, 1), (3, 2, 1), (4, 3, 2)])
        award = card_key('premium_all')
        game = DuelGame(seed=213, achievements=((award,), ()))
        keep_hands(game)
        p = game._players[0]
        p.energy = 5
        merit = card_to(game, 0, award)
        game.apply(0, dict(type='play', card=merit.uid))
        discounted = next(card for card in p.hand if card.deployment_discount)
        price = discounted.command_cost
        p.energy = price
        self.assertEqual(discounted.view()['cost'], max(0, discounted.spec.cost-2))
        self.assertNotIn(discounted.uid, {c['uid'] for c in game.view(1)['players'][0]['hand']})
        action = next(a for a in game.legal_actions(0) if a.get('card') == discounted.uid and a['type'] == 'play')
        game.apply(0, action)
        self.assertIn(discounted, p.board)
        self.assertEqual((p.energy, discounted.command_cost), (0, discounted.spec.cost))

    def test_supply_blockade_delays_only_the_opposing_normal_draw(self):
        award = card_key('numbers_top10')
        game, ship, _ = skirmish(((award,), ()))
        card_to(game, 0, 'reef', 'board')
        merit = card_to(game, 0, award)
        game.apply(0, dict(type='play', card=merit.uid, target=ship.uid))
        enemy = game._players[1]
        count = len(enemy.hand)
        self.assertTrue(game.view(1)['players'][1]['supply_delayed'])
        game.apply(0, dict(type='end'))
        self.assertEqual(len(enemy.hand), count)
        self.assertTrue(game._draw(1))
        self.assertEqual(len(enemy.hand), count+1)
        game.apply(1, dict(type='end'))
        self.assertEqual(len(enemy.hand), count+2)
        self.assertFalse(enemy.supply_delayed)
        game.apply(0, dict(type='end'))
        self.assertEqual(len(enemy.hand), count+3)

    def test_suppression_expires_on_target_turn_and_feint_changes_contest_weight(self):
        pac, feint = card_key('main_battery_accuracy'), card_key('christopher_colombo')
        game = DuelGame(seed=213, achievements=((pac, feint), ()), battle_mode='conquest')
        keep_hands(game)
        player = game._players[0]
        player.energy = 5
        scout = card_to(game, 0, 'tide', 'board', ready=True)
        target = card_to(game, 1, 'dawn', 'board')
        base, counter = target.attack, target.retaliation
        game.apply(0, dict(type='play', card=card_to(game, 0, pac).uid, target=target.uid))
        self.assertEqual((target.attack, target.retaliation), (base-2, counter-2))
        self.assertIn('suppressed', {s['key'] for s in target.view()['statuses']})
        game.apply(0, dict(type='play', card=card_to(game, 0, feint).uid, target=scout.uid))
        site=game.conquest.points[0]
        game.apply(0, dict(type='end', contest=scout.uid, point=site['name']))
        self.assertEqual(game.conquest.pending[0], (scout.uid,site['name'],1))
        self.assertFalse(scout.contest_bonus)
        self.assertTrue(target.suppressed)
        game.apply(1, dict(type='end'))
        self.assertFalse(target.suppressed)
        self.assertEqual(target.attack, base)

    def test_truce_returns_hidden_reaction_and_hero_refits_a_destroyer(self):
        award = card_key('draws')
        game, hull, _ = skirmish((('hero', award), ('bulwark',)))
        p, enemy = game._players
        trap = card_to(game, 1, 'bulwark', 'trap')
        self.assertEqual(game.view(0)['players'][1]['trap'], {'hidden': True})
        peace = card_to(game, 0, award)
        game.apply(0, dict(type='play', card=peace.uid))
        self.assertIn(trap, enemy.hand)
        self.assertIsNone(game.view(0)['players'][1]['trap'])
        self.assertEqual(game.view(0)['players'][1]['hand'], [])
        shot = dict(type='ability', card=hull.uid, ability='torpedo', lanes=[1])
        game.apply(0, shot)
        self.assertGreater(hull.equipment.cooldowns['torpedo'], 0)
        self.assertNotIn(shot, game.legal_actions(0))
        game.apply(0, dict(type='play', card=card_to(game, 0, 'hero').uid, target=hull.uid))
        self.assertEqual(hull.equipment.cooldowns['torpedo'], 0)
        game.apply(0, shot)
        self.assertEqual(len(game.view(0)['torpedo_waves']), 2)
        move = next(a for a in game.legal_actions(0) if a['type'] == 'reposition' and a['card'] == hull.uid)
        command = p.energy
        game.apply(0, move)
        self.assertEqual(p.energy, command)
        self.assertFalse(hull.equipment.free_reposition)

    def test_mulligan_and_rejected_commands_are_atomic_and_seat_private(self):
        game = DuelGame(seed=309, first=1)
        own = game.view(1)
        self.assertEqual(own['phase'], 'mulligan')
        self.assertEqual(len(own['legal']), 16)
        old_hand = [c['uid'] for c in own['players'][1]['hand']]
        self.assertEqual(game.view(0)['players'][1]['hand'], [])
        self.assertFalse(any(uid in json.dumps(game.view(None)) for uid in old_hand))
        attempts = [(1, {'type': 'mulligan', 'cards': [old_hand[0]]*2}),
                    (0, {'type': 'mulligan', 'cards': []}), (True, {'type': 'mulligan', 'cards': []}),
                    (1, {'type': 'mulligan', 'cards': [], 'spoof': 2})]
        for seat, invalid in attempts:
            with self.assertRaises(ValueError):
                game.apply(seat, invalid)
            self.assertEqual(game.view(1), own)
        game.apply(1, {'type': 'mulligan', 'cards': old_hand[::-1]})
        self.assertFalse(set(old_hand).intersection(c['uid'] for c in game.view(1)['players'][1]['hand']))
        game.apply(0, {'type':'mulligan', 'cards':[]})
        self.assertEqual((game.active,game._players[1].energy,len(game._players[1].hand)), (1,2,4))
        game.apply(1, {'type':'end'})
        self.assertEqual((game.active,game._players[0].energy,len(game._players[0].hand)), (0,2,5))

    def test_response_and_pass_resolve_simultaneously_and_enable_different_finishes(self):
        for react in (True, False):
            with self.subTest(react=react):
                game, ship, guard = skirmish()
                trap = card_to(game, 1, 'smoke', 'trap')
                cape = card_to(game, 0, 'cape')
                pursuit = card_to(game, 0, 'pursuit')
                game.apply(0, dict(type='play',card=cape.uid,target=guard.uid))
                self.assertEqual((guard.hp, cape.ready, game._players[0].energy), (2,False,1))
                self.assertNotIn(dict(type='attack',card=ship.uid,target='flagship'), game.legal_actions(0))
                ship.merit_bonus = 1  # A three-damage HE hit leaves one damage after the smoke reaction.
                game.apply(0, dict(type='attack',card=ship.uid,target=guard.uid,shell='HE'))
                self.assertEqual((game.phase,game.actor,ship.hp,guard.hp), ('reaction',1,4,2))
                self.assertNotIn(trap.uid,json.dumps(game.view(0)))
                self.assertEqual(game.view(0)['legal'], [])
                game.apply(1, dict(type='react' if react else 'pass'))
                player, enemy = game._players
                self.assertEqual((game.actor,game.phase,ship.hp), (0,'main',2))
                play = dict(type='play',card=pursuit.uid,target='flagship')
                if react:
                    self.assertEqual((guard.hp, enemy.reserve, enemy.trap), (1,0,None))
                    self.assertNotIn(play, game.legal_actions(0))
                    game.apply(0, dict(type='end',guard=cape.uid))
                    self.assertEqual((player.reserve, enemy.hp, cape.guard), (1,7,True))
                else:
                    self.assertNotIn(guard, enemy.board)
                    self.assertIs(enemy.trap, trap)
                    game.apply(0, play)
                    self.assertEqual((player.energy,enemy.hp), (0,5))

    def test_peek_only_for_owner_and_expiration(self):
        game, ship, guard = skirmish()
        watch = card_to(game, 0, 'watch')
        trap = card_to(game, 1, 'smoke','trap')
        game.apply(0, dict(type='play',card=watch.uid))
        self.assertEqual(game.view(0)['players'][1]['trap']['key'], 'smoke')
        self.assertNotIn(trap.uid,json.dumps(game.view(None)))
        game.apply(0, dict(type='end',guard=ship.uid))
        self.assertEqual(game.view(0)['players'][1]['trap'], {'hidden': True})
        self.assertEqual(game.view(1)['players'][1]['trap']['uid'], trap.uid)

    def test_redirect_mine_and_boost(self):
        game, ship, guard = skirmish((('hero','mines'), ('bulwark','watch')))
        redirect = card_to(game, 1, 'reef', 'board')
        card_to(game, 1, 'bulwark','trap')
        hero = card_to(game, 0, 'hero')
        mine = card_to(game, 0, 'mines')
        game.apply(0, dict(type='play',card=hero.uid,target=ship.uid))
        game.apply(0, dict(type='play',card=mine.uid,target=guard.uid))
        game.apply(0, dict(type='attack',card=ship.uid,target=guard.uid))
        self.assertIn(dict(type='react',target=redirect.uid), game.legal_actions(1))
        game.apply(1, dict(type='react',target=redirect.uid))
        self.assertEqual((guard.hp, redirect.hp, ship.hp), (1,1,2))
        game.apply(0, dict(type='end'))
        self.assertEqual((ship.hp, ship.attack), (1,3))
        game.apply(1, dict(type='attack',card=guard.uid,target='flagship'))
        self.assertNotIn(guard, game._players[1].board)
        self.assertEqual(game._players[0].hp, 16)

    def test_capacity_new_ship_cannot_attack_and_fatigue_ends_match(self):
        game, ship, guard = skirmish()
        for key in ('reef','wake','cape'):
            card_to(game, 0, key, 'board')
        fresh = card_to(game, 0, 'dawn')
        self.assertNotIn(dict(type='play',card=fresh.uid),game.legal_actions(0))
        defender = game._players[1]
        defender.deck.clear()
        defender.hp, defender.fatigue = 2, 1
        game.apply(0, dict(type='end'))
        self.assertEqual((game.phase,game.winner,game.actor,defender.hp), ('finished',0,None,0))
        self.assertEqual(game.view(1)['legal'], [])

    def test_hero_needs_ready_destroyer_and_mines_need_a_visible_target(self):
        game, ship, enemy = skirmish((('hero', 'mines'), ('bulwark', 'watch')))
        hero = card_to(game, 0, 'hero')
        mines = card_to(game, 0, 'mines')
        game._players[0].energy = 7
        buff = dict(type='play', card=hero.uid, target=ship.uid)
        mark = dict(type='play', card=mines.uid, target=enemy.uid)
        ship.ready = False
        enemy.equipment.smoke = 'smoke'
        self.assertNotIn(buff, game.legal_actions(0))
        self.assertNotIn(mark, game.legal_actions(0))
        ship.ready = True
        enemy.equipment.smoke = ''
        game.apply(0, buff)
        game.apply(0, mark)
        self.assertEqual((ship.attack, enemy.mined), (5, True))

    def test_bulwark_splits_remaining_hit_and_cover_armor_does_not_reduce_the_same_hit_twice(self):
        game, ship, target = skirmish((('hero', 'mines'), ('bulwark', 'watch')))
        cover = card_to(game, 1, 'dawn', 'board')
        card_to(game, 1, 'bulwark', 'trap')
        game._players[1].reserve = 1
        target.equipment.smoke = 'short_smoke'
        cover.hp = 7
        ship.merit_bonus = 1  # Leave one damage for the cover to absorb after the target's defenses.
        game.apply(0, dict(type='attack', card=ship.uid, target=target.uid, shell='HE'))
        game.apply(1, dict(type='react', target=cover.uid))
        self.assertEqual((cover.hp, target.hp), (6, 4))
        self.assertTrue(all(event['impact'] == 'cannon' for event in game.view(0)['events'] if event['type'] == 'hit'))

    def test_exact_hull_id_deployment_lasts_until_next_own_turn_after_withdrawal(self):
        variant = next(key for key, spec in CATALOG.items() if spec.rules_key == 'tide' and key != 'tide')
        fleet = ('tide', variant, 'cape', 'wake', 'dusk', 'dawn')
        g = DuelGame(seed=12, lineups=(fleet, fleet))
        keep_hands(g)
        p = g._players[0]
        p.energy = 7
        copies = [c for c in p.hand + p.deck if c.spec.key == 'tide']
        self.assertEqual(len(copies), 1)
        first = copies[0]
        edition = next(c for c in p.hand + p.deck if c.spec.key == variant)
        for card in (first, edition):
            if card in p.deck:
                p.deck.remove(card)
                p.hand.append(card)
        def deploy(c):
            return {'type':'play', 'card':c.uid}
        g.apply(0, deploy(first))
        self.assertIn(deploy(edition), g.legal_actions(0))
        g.apply(0, deploy(edition))
        self.assertEqual([c.spec.rules_key for c in p.board], ['tide', 'tide'])
        self.assertEqual(first.equipment.charges, edition.equipment.charges)
        self.assertEqual(first.view()['signature'], edition.view()['signature'])
        self.assertNotEqual(first.spec.ship_id, edition.spec.ship_id)
        g.apply(0, {'type':'end'})
        g.apply(1, {'type':'end'})
        g.apply(0, {'type':'withdraw', 'card':first.uid})
        before = g.view(0)
        with self.assertRaises(ValueError):
            g.apply(0, deploy(first))
        self.assertEqual(g.view(0), before)
        private_copy = next(c for c in before['players'][0]['hand'] if c['uid'] == first.uid)
        self.assertTrue(private_copy['deployment_locked'])
        self.assertEqual(g.view(1)['players'][0]['hand'], [])
        self.assertEqual(g.view(1)['players'][0]['deployed_ship_ids'], [first.spec.ship_id])
        g.apply(0, {'type':'end'})
        other = card_to(g, 1, 'tide')
        self.assertIn(deploy(other), g.legal_actions(1))
        g.apply(1, {'type':'end'})
        self.assertIn(deploy(first), g.legal_actions(0))
        self.assertFalse(g.view(0)['players'][0]['deployed_ship_ids'])

    def test_forecast_obeys_visible_damage_and_never_distinguishes_trap_identity(self):
        g = DuelGame(seed=9, lineups=(('dawn','tide','dusk','cape','wake','reef'),
                                     ('solstice','tide','dusk','cape','wake','reef')))
        keep_hands(g)
        shooter = card_to(g, 0, 'dawn', 'board', ready=True)
        defender = card_to(g, 1, 'solstice', 'board', ready=True)
        shooter.mined = True
        defender.equipment.smoke = 'short_smoke'
        defender.guard = True
        g._players[1].reserve = 1
        card_to(g, 1, 'smoke', 'trap')
        preview = g.view(0)['attack_previews'][shooter.uid][defender.uid]
        original = g._players[1].trap
        g._players[1].hand.append(original)
        card_to(g, 1, 'flare', 'trap')
        self.assertEqual(preview, g.view(0)['attack_previews'][shooter.uid][defender.uid])
        self.assertTrue(preview['possible_response'])
        self.assertEqual(g.view(None)['attack_previews'], {})
        self.assertEqual(g.view(1)['attack_previews'], {})
        self.assertEqual(defender.equipment.smoke, 'short_smoke')
        g.apply(0, {'type':'attack', 'card':shooter.uid, 'target':defender.uid})
        self.assertEqual((shooter.hp, defender.hp), (preview['attacker_hp'], preview['target_hp']))

    def test_conquest_contest_resolves_after_both_seats_and_before_another_draw(self):
        g = DuelGame(seed=3, battle_mode='conquest')
        keep_hands(g)
        ship = card_to(g,0,'tide','board',ready=True)
        site = g.conquest.points[0]
        site.update(u=.5,v=.84)
        self.assertIsNone(site['owner'])
        view = g.view(0)
        for action in (dict(type='end', guard=ship.uid, contest=ship.uid), dict(type='end',contest='enemy-uid')):
            with self.assertRaises(ValueError):
                g.apply(0,action)
            self.assertEqual(g.view(0),view)
        g.apply(0,dict(type='end', contest=ship.uid, point=site['name']))
        self.assertIsNone(g.view(1)['conquest']['pending_order'])
        self.assertEqual(g.view(0)['conquest']['pending_order']['uid'],ship.uid)
        self.assertIsNone(site['owner'])
        g.conquest.score[0] = 999
        p = g._players[0]
        turns, hand = p.turns, [c.uid for c in p.hand]
        p.deck.clear()
        p.hp = 1
        g.apply(1,dict(type='end'))
        self.assertEqual((g.winner, g.phase, g.victory_reason), (0, 'finished', '舰队比分达到 1000'))
        self.assertEqual((turns, hand, 1), (p.turns, [c.uid for c in p.hand], p.hp))
        self.assertEqual(g.view(None)['conquest']['score'][0], 1000)
        self.assertEqual(site['owner'],0)

    def test_conquest_sink_and_zero_clamp_only_count_a_removed_ship_once(self):
        game = DuelGame(seed=2, battle_mode='conquest')
        keep_hands(game)
        attacker = card_to(game,0,'tide','board',ready=True)
        victim = card_to(game,1,'dusk','board')
        victim.hp = 1
        victim.lane = 1
        victim.gun_bloom_km = 12  # The destroyer was observed firing before this finishing salvo.
        game.conquest.score = [240,60]
        game.apply(0, {'type':'attack','card':attacker.uid,'target':victim.uid})
        game._sweep()
        self.assertEqual(game.conquest.losses,[0,1])
        self.assertEqual(game.conquest.score,[280,0])
        self.assertEqual((game.winner,game.victory_reason),(0,'敌方比分归零'))
        self.assertIsNone(DuelGame(seed=2).view(None)['conquest'])

    def test_bot_matches_complete_and_replay_deterministically(self):
        for seed in (11,32,118,405,901):
            game = DuelGame(seed, first=seed%2)
            while game.winner is None:
                action = game.bot_action()
                self.assertIn(action, game.legal_actions(game.actor))
                game.apply(game.actor, action)
                self.assertLessEqual(game.revision, 600)
                for p in game._players:
                    self.assertLessEqual(len(p.board), BOARD_LIMIT)
                    self.assertEqual(len(p.hand)+len(p.deck)+len(p.board)+bool(p.trap)+p.discard_count, 18)
            replay = DuelGame(seed, first=seed%2)
            for seat, command in game.history:
                replay.apply(seat, command)
            self.assertEqual(game.view(None),replay.view(None))
            self.assertEqual(game.view(0),replay.view(0))


if __name__ == '__main__':
    unittest.main()

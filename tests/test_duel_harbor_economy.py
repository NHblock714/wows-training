import unittest

from test_duel_sectors import berth, game
from wows_training import duel_timed
from wows_training.duel_engine import TRAINING_SHIPS


def order(ship,zone):
    return dict(type='end', contest=ship.uid, point=zone)


class HarborEconomyTests(unittest.TestCase):
    def test_free_entry_uses_one_berth_but_discount_and_payment_wait_for_sortie(self):
        table = game()
        player = table._players[0]
        ship = next(c for c in player.hand if c.spec.kind == 'ship')
        ship.deployment_discount = 1
        price = ship.command_cost
        self.assertGreater(price,0)
        player.energy = 0
        self.assertEqual(next(c for c in table.view(0)['players'][0]['hand'] if c['uid']==ship.uid)['play_cost'],0)
        table.apply(0,dict(type='play',card=ship.uid))
        view = table.view(0)
        self.assertIn(ship,player.board)
        self.assertEqual((player.energy,ship.sector,ship.command_cost),(0,'home',price))
        self.assertEqual(view['conquest']['dispatch_cost'][ship.uid]['A'],price)
        self.assertNotIn(ship.uid,table.view(1)['conquest']['dispatch_cost'])
        self.assertNotIn(ship.uid,table.view(None)['conquest']['dispatch_cost'])
        self.assertFalse(any(a['type']=='withdraw' or a.get('contest')==ship.uid for a in view['legal']))
        for bad in (order(ship,'A'),dict(type='withdraw',card=ship.uid)):
            with self.assertRaises(ValueError):
                table.apply(0,bad)
        self.assertEqual(ship.command_cost,price)
        player.energy = price
        table.apply(0,order(ship,'A'))
        self.assertEqual((player.reserve,ship.command_cost,ship.sector),(0,ship.spec.cost,'A'))
        self.assertEqual([e['cost'] for e in table.view(0)['events'] if e['type']=='dispatch_cost'],[price])
        self.assertFalse(any(e['type']=='dispatch_cost' for e in table.view(1)['events']))

    def test_return_uses_original_speed_tariff_and_preserves_ship_and_fleet(self):
        table = game()
        ship = berth(table,0,'dawn','A',2)
        player = table._players[0]
        ship.hp -= 2
        ship.equipment.reloading = 4
        hull_hp = ship.hp
        fee = duel_timed.withdraw_cost(ship)
        self.assertGreater(fee,0)
        player.energy = 0
        view = table.view(0)
        self.assertEqual(view['conquest']['dispatch_cost'][ship.uid]['home'],fee)
        self.assertEqual(view['conquest']['dispatch_cost'][ship.uid]['B'],fee)
        self.assertNotIn(order(ship,'B'),view['legal'])
        self.assertNotIn(order(ship,'home'),view['legal'])
        ship.equipment.sprinted = True
        self.assertEqual(table.view(0)['conquest']['dispatch_cost'][ship.uid]['home'],fee-1)
        ship.equipment.sprinted = False
        player.energy = fee+1
        before_draw = len(player.hand)
        table.apply(0,order(ship,'home'))
        self.assertEqual((player.reserve,len(player.hand)),(1,before_draw))
        self.assertNotIn(ship,player.hand)
        for step in range(12):
            if ship.uid not in table.conquest.passages[0]:
                break
            table.apply(table.actor,dict(type='end'))
        self.assertNotIn(ship.uid,table.conquest.passages[0])
        self.assertIs(ship,next(c for c in player.board if c.uid==ship.uid))
        self.assertEqual((ship.sector,ship.hp,ship.off_board),('home',hull_hp,False))
        self.assertLess(ship.equipment.reloading,4)
        self.assertEqual(table.view(0)['conquest']['dispatch_cost'][ship.uid]['B'],ship.spec.cost)

    def test_frontline_transfer_is_paid_once_before_end_of_turn_reserve(self):
        # Native speeds include both thresholds themselves, not just representative hulls.
        cases = (('solstice', 23, 2), ('dawn', 27, 1),
                 ('ship_4074649040', 39.5, 1), ('ship_3760076208', 40, 0))
        for key, speed, price in cases:
            for surplus in (0, 1):
                with self.subTest(ship=key, surplus=surplus):
                    table = game((key, *(k for k in TRAINING_SHIPS if k != key))[:10])
                    player = table._players[0]
                    ship = berth(table, 0, key, 'A', 1)
                    move = order(ship, 'B')
                    self.assertEqual(ship.combat_profile['speed_knots'], speed)
                    self.assertEqual(table.view(0)['conquest']['dispatch_cost'][ship.uid]['B'], price)
                    if price:
                        player.energy = price - 1
                        revision = table.revision
                        self.assertNotIn(move, table.legal_actions(0))
                        with self.assertRaises(ValueError):
                            table.apply(0, move)
                        self.assertEqual((table.revision, ship.sector, player.energy), (revision, 'A', price - 1))
                    player.energy = price + surplus
                    self.assertIn(move, table.legal_actions(0))
                    table.apply(0, move)
                    self.assertEqual(player.reserve, surplus)
                    self.assertEqual(table.conquest.passages[0][ship.uid].destination, 'B')
                    for _ in range(16):
                        if table.conquest.passages[0][ship.uid].arrived:
                            break
                        table.apply(table.actor, dict(type='end'))
                    self.assertTrue(table.conquest.passages[0][ship.uid].arrived)
                    charges = [e['cost'] for e in table.view(0)['events'] if e['type']=='dispatch_cost']
                    self.assertEqual(charges, [price] if price else [])

    def test_active_engine_boost_reduces_frontline_transfer_quote_and_actual_cost(self):
        thor = 'ship_4284429616'
        for key, boost in (('cape', 'engine_boost'), (thor, 'timed_boost')):
            with self.subTest(ship=key):
                table = game((key, *(k for k in TRAINING_SHIPS if k != key))[:10])
                ship = berth(table, 0, key, 'A', 0)
                self.assertEqual(table.view(0)['conquest']['dispatch_cost'][ship.uid]['B'], 1)
                table.apply(0, dict(type='ability', card=ship.uid, ability=boost))
                table._players[0].energy = 0
                view = table.view(0)
                self.assertEqual(view['conquest']['dispatch_cost'][ship.uid]['B'], 0)
                self.assertIn(order(ship, 'B'), view['legal'])
                table.apply(0, order(ship, 'B'))
                self.assertEqual(table._players[0].reserve, 0)
                self.assertFalse(any(e['type']=='dispatch_cost' for e in table.view(0)['events']))

    def test_bots_recall_damaged_threatened_ship_and_can_launch_with_exact_budget(self):
        for level in ('cadet','standard','veteran'):
            with self.subTest(level=level):
                table=game()
                ship=berth(table,0,'reef','A',1)
                ship.hp=1
                hostile=berth(table,1,'dawn','A',1)
                hostile.equipment.radar_designated=True
                self.assertEqual(table.bot_action(level),order(ship,'home'))
                table.apply(0,order(ship,'home'))
                table=game()
                ship=berth(table,0,'reef','home',0)
                player=table._players[0]
                player.deck.extend(player.hand)
                player.hand.clear()
                player.energy=ship.spec.cost
                for _ in range(8):
                    action=table.bot_action(level)
                    table.apply(0,action)
                    if action['type']=='end':
                        break
                self.assertEqual(action.get('contest'),ship.uid)
                self.assertIn(action['point'],table.conquest.sites)
                self.assertEqual(player.reserve,0)

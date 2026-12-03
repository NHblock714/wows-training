from dataclasses import replace
import json
from pathlib import Path
import unittest

from test_duel_engine import card_to, keep_hands
from wows_training.duel_engine import DEFAULT_SHIPS, DuelGame
from wows_training.duel_equipment import OPENING_PREPARATION
from wows_training.duel_match import DEFAULT_MATCH, TURN_TIME_SECONDS


PIONEER = 'ship_3550393712'
THOR = 'ship_4284429616'


def kit_view(card, key):
    return next(a for a in card.view()['abilities'] if a['key'] == key)


class ConsumableStartupTests(unittest.TestCase):
    def test_positive_native_fields_and_zero_delay_for_regular_radar(self):
        root = Path(__file__).resolve().parents[1] / 'src/wows_training'
        data = json.loads((root/'duel_consumable_startup.json').read_text(encoding='utf8'))
        repair = json.loads((root/'duel_repair_metadata.json').read_text(encoding='utf8'))
        self.assertEqual((data['gameparams_sha256'], data['idx_sha256'], data['crc32']),
                         (repair['gameparams_sha256'], repair['idx_sha256'], repair['crc32']))
        self.assertEqual(data['coverage']['delayed_ships'], len(OPENING_PREPARATION))
        self.assertEqual(data['coverage']['squadron_delayed'], 0)
        for sid, key, seconds in (
                ('3550393712','radar',270), ('3550393712','sub_surveillance',270),
                ('4284429616','radar',270), ('3539941360','radar',270), ('3319740400','radar',270),
                ('4179015120','sub_surveillance',275), ('4074157872','sub_surveillance',330),
                ('3518969840','support_repair',90)):
            self.assertEqual(OPENING_PREPARATION[sid][key]['seconds'], seconds)
        game = DuelGame(seed=27)
        keep_hands(game)
        ship = card_to(game,0,'reef','board')
        self.assertNotIn('initial_delay_s',kit_view(ship,'radar'))
        self.assertIn(dict(type='ability',card=ship.uid,ability='radar'),game.legal_actions(0))

    def test_countdown_uses_elapsed_match_time_in_every_zone_and_restarts_next_game(self):
        lineup = (PIONEER,THOR,*DEFAULT_SHIPS[:4])
        game = DuelGame(seed=4, first=0, battle_mode='conquest', lineups=(lineup,DEFAULT_SHIPS),
                        config=replace(DEFAULT_MATCH,best_of=3))
        keep_hands(game)
        pioneer = card_to(game,0,PIONEER,'board')
        thor = card_to(game,0,THOR)
        player = game._players[0]
        player.hand.remove(thor)
        player.deck.insert(0,thor)
        activate = dict(type='ability',card=pioneer.uid,ability='radar')
        with self.assertRaises(ValueError):
            game.apply(0,activate)
        for tick in range(1,15):
            game.apply(game.actor,dict(type='end'))
            remaining = max(0,270 - tick * TURN_TIME_SECONDS)
            for card in (pioneer,thor):
                self.assertEqual(kit_view(card,'radar')['initial_remaining_s'],remaining)
                self.assertEqual(kit_view(card,'radar')['cooldown'],0)
        self.assertIn(thor,player.deck)
        game.apply(0,activate)
        self.assertEqual(kit_view(pioneer,'radar')['cooldown'],3)
        self.assertFalse(kit_view(pioneer,'radar')['initial_remaining_turns'])
        card_to(game,0,THOR)
        self.assertFalse(kit_view(thor,'radar')['initial_remaining_s'])

        while game.phase!='finished':
            game.apply(game.actor,dict(type='end'))
        for seat in (0,1):
            game.apply(seat,dict(type='series_ready',round=1))
        self.assertEqual(game.series_round,2)
        fresh = card_to(game,0,THOR)
        self.assertEqual((kit_view(fresh,'radar')['initial_remaining_s'],kit_view(fresh,'radar')['cooldown']), (270,0))

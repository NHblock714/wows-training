import unittest

from wows_training.career_rating import ship_power
from wows_training.duel_card_rating import project_duel_cards


def snapshot(*, ranks=None, checked=(), **identity):
    board = {'source': 'wows-numbers', 'region': 'asia', 'account_id': '17',
             'ship_ranks': ranks or {}, 'checked_ship_ids': list(checked), 'observed_on': '2026-11-25'}
    board.update(identity)
    return {'account_status': 'ok', 'numbers_rankings_status': 'ok', 'numbers_rankings': board,
            'account_id': '17', 'region': 'asia'}


def ship(power, *, tier=10, battles=100, sid='101'):
    return {'ship_id': sid, 'tier': tier, 'battles': battles, 'ship_battle_power': power}


class DuelCardRatingTests(unittest.TestCase):
    def test_glorioso_test_statistics_do_not_unlock_a_career_card(self):
        rows = [ship(29999, sid='3550426544'), ship(29999, sid='3298768880')]
        project_duel_cards(rows, 'pvp', snapshot(ranks={'3550426544': 1, '3298768880': 2}))
        self.assertNotIn('duel_card', rows[0])
        self.assertEqual(rows[1]['duel_card']['rarity'], '红')

    def test_bracket_rentals_are_not_duel_cards_even_in_a_ranked_snapshot(self):
        rows = [ship(29999, sid='3337500656'), dict(ship(23000), name='［试验记录］')]
        project_duel_cards(rows, 'pvp', snapshot(ranks={'3337500656': 1, '101': 2}))
        self.assertTrue(all('duel_card' not in row for row in rows))

    def test_weighted_power_boundaries_and_permanent_stat_bonuses(self):
        limits = [(3576, '白', '绿'), (7123, '绿', '蓝'), (16247, '蓝', '紫'), (27724, '紫', '金')]
        for limit, below, at in limits:
            rows = [ship(limit-1), ship(limit)]
            project_duel_cards(rows, 'pvp', snapshot())
            self.assertEqual([row['duel_card']['rarity'] for row in rows], [below, at])
        rows = [ship(ship_power(2450, n), battles=n) for n in (1, 25, 50, 100)]
        project_duel_cards(rows, 'pvp', snapshot())
        self.assertEqual([row['duel_card']['rarity'] for row in rows], ['白', '绿', '蓝', '金'])
        self.assertEqual([(r['duel_card']['attack_bonus'], r['duel_card']['health_bonus']) for r in rows],
                         [(0, 0), (0, 1), (1, 1), (2, 2)])

    def test_confirmed_rank_overrides_even_when_partial_or_pr_missing(self):
        for rank in (1, 10):
            rows = [ship(None, battles=None), ship(0, sid='102'), ship(None, sid='103')]
            data = snapshot(ranks={'101': rank}, checked=['102'])
            data['numbers_rankings_status'] = 'cached'
            project_duel_cards(rows, 'pvp', data)
            red, verified, provisional = (row['duel_card'] for row in rows)
            self.assertEqual((red['rarity'], red['rank'], red['rank_status'], red['observed_on']),
                             ('红', rank, 'confirmed', '2026-11-25'))
            self.assertEqual((red['attack_bonus'], red['health_bonus']), (2, 3))
            self.assertEqual((verified['rarity'], verified['rank_status']), ('白', 'outside'))
            self.assertEqual((provisional['rarity'], provisional['rank_status']), (None, 'unknown'))

    def test_wrong_identity_mode_tier_or_no_play_does_not_mint(self):
        for identity in ({'region': 'na'}, {'account_id': '18'}, {'source': 'other'}):
            row = ship(29999)
            project_duel_cards([row], 'pvp', snapshot(ranks={'101': 2}, **identity))
            self.assertEqual((row['duel_card']['rarity'], row['duel_card']['rank_status']), ('金', 'unknown'))
        for mode, tier, n, ranks in [('pvp_solo', 10, 100, {'101': 3}), ('pvp', 11, 100, {'101': 1}),
                                      ('pvp', 9, 100, {'101': 1}), ('pvp', 10, 0, {})]:
            row = ship(20000, tier=tier, battles=n)
            project_duel_cards([row], mode, snapshot(ranks=ranks))
            self.assertNotIn('duel_card', row)

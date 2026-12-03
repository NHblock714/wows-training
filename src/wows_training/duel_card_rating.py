"""Project X-tier duel cards from the career snapshot selected by the user."""
from .career_rating import number, ship_power


# WoWs Info's same-ship PR boundaries, compressed into five ordinary card grades.
# Convert them with the same full-sample power curve used by the career table.
_POWER_FLOORS = tuple((ship_power(pr, 100), grade) for pr, grade in
                      ((2450, '金'), (1750, '紫'), (1350, '蓝'), (1100, '绿'), (0, '白')))
_BONUSES = {'白': (0, 0), '绿': (0, 1), '蓝': (1, 1), '紫': (1, 2), '金': (2, 2), '红': (2, 3)}
_PROBABILITY_BONUSES = {grade: tier / 100 for tier, grade in enumerate(_BONUSES)}
# Bracketed clan rentals in build 13533378 can have a different label in older snapshots.
_BRACKET_RENTALS = frozenset("""
3315513040 3332323024 3333371888 3333404368 3335501808 3337500656 3338548944
3340645840 3340678608 3340678960 3340711728 3340711888 3340744656
""".split())

# Update 15.11 explicitly lists Glorioso as a test ship even though it has an encyclopedia entry.
TEST_SHIP_IDS = frozenset({'3550426544'})


def duel_rarity_bonus(grade):
    """Return the shared attack and durability bonus; unknown ratings have no bonus."""
    return _BONUSES.get(grade, (None, None))


def duel_probability_bonus(grade):
    """Return the additive weapon accuracy and conditional evasion modifiers."""
    bonus = _PROBABILITY_BONUSES.get(grade, 0.0)
    return bonus, bonus


def project_duel_cards(ships, mode, snapshot):
    """Attach derived card data to eligible rows. Raw snapshots remain immutable."""
    if mode != 'pvp' or snapshot.get('account_status') != 'ok':
        return
    from .duel_fleet_catalog import HULLS
    playable = {hull['ship_id'] for hull in HULLS.values()}
    board = snapshot.get('numbers_rankings')
    if (snapshot.get('numbers_rankings_status') not in ('ok', 'cached') or not isinstance(board, dict)
            or board.get('source') != 'wows-numbers'
            or not snapshot.get('account_id') or board.get('account_id') != snapshot['account_id']
            or not snapshot.get('region') or board.get('region') != snapshot['region']):
        board = {}
    # account_rankings has already validated the regional source, order, ranks and date.
    ranks = board.get('ship_ranks') or {}
    checked = set(board.get('checked_ship_ids') or ())
    for row in ships:
        if row.get('tier') != 10:
            continue
        ship_id = str(row['ship_id'])
        name = str(row.get('name') or '').strip()
        if ship_id not in playable or ship_id in TEST_SHIP_IDS or ship_id in _BRACKET_RENTALS or (name[:1], name[-1:]) in (('[', ']'), ('［', '］')):
            row.pop('duel_card', None)
            continue
        rank = ranks.get(ship_id)
        confirmed = type(rank) is int and 1 <= rank <= 10
        battles = row.get('battles')
        played = number(battles) and battles > 0
        if not played and not confirmed:
            continue
        power = row.get('ship_battle_power')
        base = (next(grade for floor, grade in _POWER_FLOORS if power >= floor)
                if played and number(power) else None)
        grade = '红' if confirmed else base
        attack, health = duel_rarity_bonus(grade)
        row['duel_card'] = dict(rarity=grade, base_rarity=base, attack_bonus=attack, health_bonus=health,
                                rank=rank if confirmed else None,
                                rank_status='confirmed' if confirmed else 'outside' if ship_id in checked else 'unknown',
                                observed_on=board.get('observed_on'))

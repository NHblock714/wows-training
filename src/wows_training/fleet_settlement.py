"""A two-fleet scoreboard from roster-bound public post-battle results."""
from collections import Counter

from .ordinary_replay import CURRENT, OLD, number
from .performance_evidence import _settlements, verified_result_profile


_PUBLIC_STATS = {
    'damage': 'damage', 'spotting_damage': 'scouting_damage',
    'kills': 'ships_killed', 'base_xp': 'exp',
}
_AIRCRAFT_FIELDS = ('planes_killed_by_ship', 'planes_killed_by_plane')
_SOURCES = {CURRENT: 'verified_15.10_common_results', OLD: 'verified_15.9_common_results'}


def _agreed(values):
    known = [v for v in values if v is not None]
    return known[0] if known and all(v == known[0] for v in known) else None


def _aircraft_kills(row):
    counts = row.get('aircraft_kills_by_source') or {}
    values = [counts.get(k) for k in _AIRCRAFT_FIELDS]
    if all(type(v) is int and number(v) for v in values):
        return sum(values)
    return None


def _stats(rows, version):
    metrics = rows if version == CURRENT else [r.get('battle_metrics') or {} for r in rows]
    values = {}
    for key, field in _PUBLIC_STATS.items():
        recorded = [r[field] for r in metrics if r.get(field) is not None]
        valid = all(number(v) and (key not in ('kills', 'base_xp') or type(v) is int) for v in recorded)
        values[key] = _agreed(recorded) if valid else None
    values['aircraft_kills'] = _agreed(_aircraft_kills(row) for row in rows)
    return values


def build_fleet_settlement(report, review):
    """Return every review participant, preserving its navigation index and unknown totals."""
    version = str(report.get('replay_version') or '').replace(',', '.')
    verified = (version in _SOURCES and verified_result_profile(report, version)
                and report.get('winner_source') == _SOURCES[version]
                and not any(report.get(k) for k in ('multiview', 'post_battle_result_errors', 'framing_error')))
    roster = report.get('roster') or []
    entity_counts = Counter(p.get('shipId') for p in roster)
    account_counts = Counter(p.get('accountDBID') for p in roster)
    groups = {}
    known_cells = 0
    participants = review.get('participants') or []
    for index, participant in enumerate(participants):
        # build_review preserves roster order, including header-only entries without entity IDs.
        player = roster[index] if index < len(roster) else {}
        entity = participant.get('entity_id')
        team = participant.get('team_id')
        same_hull = ((entity, participant.get('ship_id'), team, participant.get('name')) ==
                     (player.get('shipId'), player.get('shipParamsId'), player.get('teamId'), player.get('name')))
        rows = []
        if (verified and same_hull and type(entity) is int and entity_counts[entity] == 1
                and type(player.get('accountDBID')) is int and account_counts[player['accountDBID']] == 1):
            rows = _settlements(report, version, player)

        clan = _agreed(r.get('clan_tag') for r in rows)
        if clan is None and same_hull:
            clan = player.get('clanTag') or player.get('clan_tag')
        stats = _stats(rows, version)
        known_cells += sum(v is not None for v in stats.values())
        side = participant.get('side')
        absolute = team if type(team) is int and team in (0, 1) else None
        title = side if side in ('我方', '敌方') else f'队伍 {absolute}' if absolute is not None else '阵营未知'
        group = groups.setdefault(title, {'title': title, 'team_id': absolute, 'players': []})
        group['players'].append({'participant_index': index, 'entity_id': entity, 'player': participant.get('name'),
                                 'clan': clan if isinstance(clan, str) and clan else None,
                                 'ship': participant.get('ship'), **stats})

    teams = sorted(groups.values(), key=lambda g: ({'我方': 0, '敌方': 1, '阵营未知': 3}.get(g['title'], 2), g['title']))
    for group in teams:
        group['players'].sort(key=lambda p: (p['base_xp'] is None, -(p['base_xp'] or 0), p['participant_index']))
    status = 'unavailable' if not known_cells else 'complete' if known_cells == len(participants) * 5 else 'partial'
    return {'status': status, 'teams': teams,
            'source_fields': {**{k: [v] for k, v in _PUBLIC_STATS.items()}, 'aircraft_kills': list(_AIRCRAFT_FIELDS)}}

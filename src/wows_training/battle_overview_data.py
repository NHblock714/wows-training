"""Replay-clock team trends and source-scoped battle settlement distributions."""
from bisect import bisect_right
from collections import defaultdict
import math

from .ordinary_replay import CURRENT, OLD, current_combat_verified, number
from .replay_battle_state import ReplayBattleState, valid_clock
from .replay_intel import FRESHNESS


def _team(value):
    return value if type(value) is int and value in (0, 1) else None


def _roster(report):
    ships = [row for row in report.get('roster') or [] if row.get('_player_kind') != 3]
    by_entity = {row['shipId']: row for row in ships
                 if type(row.get('shipId')) is int and row['shipId'] > 0 and _team(row.get('teamId')) is not None}
    paired = ((report.get('multiview') or {}).get('pairing') or {}).get('can_merge') is True
    complete = (len(by_entity) == len(ships) and {row['teamId'] for row in by_entity.values()} == {0, 1}
                and (paired or report.get('roster_matches_header') is True))
    return by_entity, complete


def _combat(report):
    combat = report.get('combat') or {}
    version = str(report.get('replay_version') or '').replace(',', '.')
    aligned = report.get('multiview') and combat.get('clock_domain') == 'battle_elapsed_seconds'
    if combat.get('schema_version') != 1 or not (version == OLD or current_combat_verified(report) or aligned):
        return {}
    return combat


def _spread(values, maximum):
    values = sorted(set(values))
    if len(values) > maximum:
        return [values[round(i * (len(values)-1) / (maximum-1))] for i in range(maximum)]
    return values


def _single_hp_rows(samples, own_team):
    """Hold own-team replicated HP, and require ongoing enemy visibility or a fresh direct read."""
    last_visible = None
    last_visibility = None
    hidden_clock = -math.inf
    hidden_offset = None
    previous_flag = None
    for row in samples:
        clock, hp, stamp = row['clock'], row.get('hp'), row.get('hp_clock')
        visible, visibility = row.get('visible_to_recorder'), row.get('visibility_clock')
        if (type(visible) is bool and valid_clock(visibility) and visibility <= clock
                and (last_visibility is None or visibility >= last_visibility
                     and (visibility > last_visibility or visible != previous_flag))):
            last_visibility, previous_flag = visibility, visible
            if visible:
                last_visible = visibility
            else:
                hidden_clock = visibility
                hidden_offset = (row.get('visibility_source') or {}).get('packet_offset')
                last_visible = None
        if not number(hp) or not valid_clock(stamp) or stamp > clock:
            yield clock, None, None
            continue
        hp_offset = (row.get('hp_source') or {}).get('packet_offset')
        same_clock_read_after_hide = (stamp == hidden_clock and type(hp_offset) is int
                                      and type(hidden_offset) is int and hp_offset > hidden_offset)
        if stamp <= hidden_clock and not same_clock_read_after_hide:
            yield clock, None, None
            continue
        # A health property reading is direct evidence around its own timestamp.
        until = stamp + FRESHNESS
        if own_team and previous_flag is not False:
            until = math.inf
        elif previous_flag is True and last_visible is not None:
            until = max(until, last_visible + FRESHNESS)
        yield (clock, hp, until) if until > clock else (clock, None, None)


def _aligned_hp_rows(samples, team):
    """Keep HP only when the contributing view still observes that ship."""
    # Track visibility by original source; union positions alone cannot validate HP.
    missing = {}
    for row in samples:
        clock, hp, stamp = row['clock'], row.get('hp'), row.get('hp_clock')
        views = row.get('visibility_by_source') or {}
        for source, view in views.items():
            status = view.get('status')
            if status == 'not_visible_recorded' or status != 'visible' and view.get('canonical_team_id') != team:
                missing[source] = clock
        source = (row.get('hp_source') or {}).get('source_sha')
        view = views.get(source) or {}
        if (number(hp) and hp >= 0 and valid_clock(stamp) and missing.get(source, -math.inf) < stamp <= clock
                and (clock-stamp < FRESHNESS or view.get('status') == 'visible' or view.get('canonical_team_id') == team)):
            yield clock, hp, min(clock + 1, stamp + FRESHNESS) if not views else clock + 1
        else:
            yield clock, None, None


def _recorded_hp_updates(samples, maximum):
    """Index the last decoded health reading independently of current visibility."""
    updates = {}
    latest_stamp, latest_hp = -math.inf, None
    for row in samples:
        clock, hp, stamp = row['clock'], row.get('hp'), row.get('hp_clock')
        if (not valid_clock(stamp) or not latest_stamp <= stamp <= clock or not number(hp)
                or maximum is not None and hp > maximum):
            continue
        if (stamp, hp) != (latest_stamp, latest_hp):
            # Do not apply a value before the first stored sample carrying it.
            updates[clock] = hp
            latest_stamp, latest_hp = stamp, hp
    return list(updates.items())


def _health_index(report, roster, combat):
    by_entity = combat.get('ships') or {}
    events = {event['clock'] for event in report.get('death_events') or [] if valid_clock(event.get('clock'))}
    death = {}
    for event in report.get('death_events') or []:
        ship, clock = event.get('victim_entity_id'), event.get('clock')
        if ship in roster and valid_clock(clock):
            death[ship] = min(death.get(ship, math.inf), clock)
    exact = set(events)
    maximums, tracks, last_readings = {}, {}, {}
    aligned = bool(report.get('multiview'))
    recorder_team = _team(report.get('host_absolute_team'))
    for ship, participant in roster.items():
        track = by_entity.get(str(ship)) or {}
        maxima = [value for value in (participant.get('maxHealth'), track.get('max_hp'))
                  if number(value) and value > 0]
        maximums[ship] = maxima[0] if maxima and len(set(maxima)) == 1 else None
        samples = sorted((row for row in track.get('samples') or [] if valid_clock(row.get('clock'))), key=lambda r:r['clock'])
        team = participant['teamId']
        states = _aligned_hp_rows(samples, team) if aligned else _single_hp_rows(samples, team == recorder_team)
        # The last same-clock packet wins. Explicit unknown snapshots break the line immediately.
        known = {clock: ((hp, until) if hp is not None and (maximums[ship] is None or hp <= maximums[ship])
                         else (None, None)) for clock, hp, until in states}
        tracks[ship] = [(clock, hp, until) for clock, (hp, until) in known.items()]
        last_readings[ship] = _recorded_hp_updates(samples, maximums[ship])
        exact.update((row['clock'] for row in samples if row.get('clock') == row.get('hp_clock')))
        previous = None
        for row in samples:
            if row.get('visible_to_recorder') is not previous:
                exact.add(row['clock'])
                previous = row.get('visible_to_recorder')
    return maximums, tracks, last_readings, death, exact


def _hp_at(track, dead, clock, cutoff):
    if dead is not None and dead <= clock:
        return 0
    if cutoff is not None and clock > cutoff:
        return None
    index = bisect_right(track, clock, key=lambda row: row[0]) - 1
    if index < 0:
        return None
    _, hp, until = track[index]
    return hp if until is not None and clock < until else None


def _estimated_team_hp(ships, current_values, last_readings, maximums, clock):
    """Prefer current HP (including confirmed sinks), then last read and initial max."""
    values = []
    assumed = carried = 0
    for ship, hp in zip(ships, current_values):
        if hp is None:
            readings = last_readings[ship]
            index = bisect_right(readings, clock, key=lambda row: row[0]) - 1
            if index >= 0:
                hp = readings[index][1]
                carried += 1
            elif maximums[ship] is not None:
                hp = maximums[ship]
                assumed += 1
        values.append(hp)
    return (sum(values) if values and None not in values else None, assumed, carried)


_TREND_METRICS = (
    ('score_diff', '比分', 30), ('hp_pct_diff', '血量比例', 5), ('hp_diff', '实际总血量', 20_000),
)


def _trend_turns(samples):
    found = []
    for metric, label, threshold in _TREND_METRICS:
        # Reset at visibility gaps. Time-distant known readings can't prove a sudden swing.
        anchor, previous_nonzero = None, None
        for row in samples:
            value, clock = row[metric], row['clock']
            if value is None:
                anchor, previous_nonzero = None, None
                continue
            if anchor is None or clock - anchor['clock'] > 30:
                anchor = row
            change = value - anchor[metric]
            if abs(change) >= threshold:
                found.append((False, abs(change)/threshold, {'clock':clock, 'before_clock':anchor['clock'],
                    'kind':'swing', 'metric':metric, 'label':label+'差快速变化', 'before':anchor[metric], 'after':value}))
                anchor = row
            if abs(value) >= threshold / 5:
                if previous_nonzero is not None and value * previous_nonzero[metric] < 0:
                    delta = abs(value - previous_nonzero[metric])
                    found.append((True, delta/threshold, {'clock':clock, 'before_clock':previous_nonzero['clock'],
                        'kind':'lead_change', 'metric':metric, 'label':label+'领先方易手',
                        'before':previous_nonzero[metric], 'after':value}))
                previous_nonzero = row
    selected = []
    for _, _, item in sorted(found, key=lambda value:(not value[0], -value[1], value[2]['clock'])):
        if all(abs(item['clock'] - row['clock']) > 8 for row in selected):
            selected.append(item)
        if len(selected) == 8:
            break
    return sorted(selected, key=lambda row: row['clock'])


def build_battle_trend(report, review, focus_entity_id=None):
    """Build bounded shared-clock rows; a missing hull never counts as zero HP."""
    duration, clock_domain = review.get('clock_max'), review.get('clock_domain')
    if not valid_clock(duration) or duration <= 0:
        duration = None
    roster, complete = _roster(report)
    host = _team(report.get('host_absolute_team'))
    focus_team = roster.get(focus_entity_id, {}).get('teamId') if focus_entity_id is not None else host
    teams = [focus_team, 1-focus_team] if complete and focus_team in (0, 1) else [0, 1]
    labels = ['我方', '敌方'] if complete and focus_team in (0, 1) else ['队伍 0', '队伍 1']
    output = {'clock_domain':clock_domain, 'duration':duration, 'teams':teams, 'team_labels':labels, 'roster_verified':complete,
              'opening_hp':[None,None],
              'samples':[], 'turns':[], 'source_fields':[]}
    if report.get('framing_error'):
        return output

    combat = _combat(report) if complete else {}
    maximums, tracks, last_readings, death, hp_clocks = _health_index(report, roster, combat)
    by_team = [[ship for ship, row in roster.items() if row['teamId'] == team] for team in teams]
    counts = [len(ships) for ships in by_team]
    max_hp = [sum(maximums[ship] for ship in ships) if complete and all(maximums[ship] is not None for ship in ships) else None
              for ships in by_team]
    output['opening_hp'] = max_hp
    opening_known = any(value is not None for value in max_hp)
    if duration is None:
        if opening_known:
            output['source_fields'].append('roster.maxHealth')
        return output

    state = ReplayBattleState(report)
    score_clocks = [clock for stream in state.score_changes.values() for clock, _ in stream if clock <= duration]
    has_tracks = any(tracks.values())
    if score_clocks:
        output['source_fields'].append('team_score_samples')
    if has_tracks:
        visibility = 'visibility_by_source' if report.get('multiview') else 'visible_to_recorder'
        output['source_fields'].extend(('combat.ships.samples.hp', f'combat.ships.samples.{visibility}'))
    if opening_known or has_tracks:
        output['source_fields'].append('roster.maxHealth')
    if death:
        output['source_fields'].append('death_events')
    if not (score_clocks or has_tracks or death):
        return output
    cutoff = combat.get('observation_end_clock') if valid_clock(combat.get('observation_end_clock')) else duration
    if (combat.get('diagnostics') or {}).get('truncated'):
        cutoff = min(cutoff, max((track[-1][0] for track in tracks.values() if track), default=0))
    step = max(1, math.ceil(duration / 700))
    clocks = sorted({0, duration, *range(0, math.ceil(duration), step), *_spread(score_clocks, 1200),
                     *_spread((clock for clock in hp_clocks if clock <= duration), 1900)})
    for clock in clocks:
        scores = [state.score(team, clock) for team in teams]
        values = [[_hp_at(tracks[ship], death.get(ship), clock, cutoff) for ship in ships] for ships in by_team]
        observed = [[hp for hp in row if hp is not None] for row in values]
        known = [len(row) for row in observed]
        observed_hp = [sum(row) if row else None for row in observed] if complete else [None, None]
        hp = [subtotal if count == total else None for subtotal, count, total in zip(observed_hp, known, counts)]
        pct = [100 * value / maximum if value is not None and maximum else None for value, maximum in zip(hp, max_hp)]
        estimates = [_estimated_team_hp(team, current, last_readings, maximums, clock)
                     for team, current in zip(by_team, values)] if complete else [(None, 0, 0)] * 2
        estimated_hp, assumed, carried = map(list, zip(*estimates))
        differences = {key: pair[0]-pair[1] if None not in pair else None
                       for key, pair in (('score_diff',scores), ('hp_diff',hp), ('hp_pct_diff',pct),
                                         ('estimated_hp_diff', estimated_hp))}
        output['samples'].append({'clock':clock, 'scores':scores, 'hp':hp, 'hp_pct':pct, 'max_hp':max_hp,
                                  'observed_hp':observed_hp, 'estimated_hp':estimated_hp,
                                  'estimated_hp_assumed':assumed, 'estimated_hp_carried':carried,
                                  'hp_known':known, 'ship_counts':counts, **differences})
    output['turns'] = _trend_turns(output['samples'])
    return output


def _valid_amount(value):
    return number(value) and value >= 0


def _settled_number(rows, key):
    from .single_battle_metrics import _unique_result

    value = _unique_result(rows, key)
    return value if _valid_amount(value) else None


def _segment(label, value, **metadata):
    return {'label':label, 'value':value, **metadata}


def _card(key, title, basis, segments, source_fields, *, total=None):
    segments = sorted((row for row in segments if _valid_amount(row['value']) and row['value'] > 0),
                      key=lambda row:(-row['value'], row['label']))
    subtotal = sum(row['value'] for row in segments)
    if not subtotal or total is not None and subtotal > total:
        return None
    if total is not None and total > subtotal:
        segments.append(_segment('未细分', total - subtotal))
    return {'id':key, 'title':title, 'unit':'点', 'total':subtotal if total is None else total,
            'basis':basis, 'segments':segments, 'source_fields':source_fields}


def _share_card(key, title, team, entity, value_for, source_fields):
    amounts = [value_for(ship) for ship in team]
    if entity not in team or not all(_valid_amount(value) for value in amounts) or not sum(amounts):
        return None
    own, total = amounts[team.index(entity)], sum(amounts)
    result = _card(key, title, f'本舰结算 ÷ 本方 {len(team)} 艘舰的结算合计',
                   [_segment('本舰', own), _segment('本方其余舰船', total - own)], source_fields, total=total)
    return dict(result, numerator=own, denominator=total, share=own/total)


def _target_amounts(rows, field, total, enemies):
    """Check uniqueness and reconcile with the independent settled total."""
    from .single_battle_metrics import _unique_result

    targets = _unique_result(rows, 'target_results')
    if not isinstance(targets, list) or not _valid_amount(total):
        return None
    seen, result = set(), {}
    for row in targets:
        if not isinstance(row, dict):
            return None
        ship, amount = row.get('entity_id'), row.get(field)
        if type(ship) is not int or ship in seen or not _valid_amount(amount):
            return None
        seen.add(ship)
        if amount:
            if ship not in enemies:
                return None
            result[ship] = amount
    return result if sum(result.values()) == total else None


def _ship_segments(amounts, participants):
    result = []
    for entity, amount in amounts.items():
        player = participants.get(entity) or {}
        ship = player.get('ship') or '未知舰船'
        name = player.get('name')
        title = f'{ship} · {name}' if name and name != '未知' else ship if player else '未知来源'
        result.append(_segment(title, amount, entity_id=entity))
    return result


def _ship_class_cards(key, title, amounts, participants, catalog, basis, fields):
    from .ship_traits import CLASSES

    groups = defaultdict(dict)
    for entity, value in amounts.items():
        ship = (participants.get(entity) or {}).get('ship_id')
        species = (catalog.get(str(ship)) or {}).get('species')
        kind = CLASSES.get(species) or ('辅助舰' if species == 'Auxiliary' else '未知舰种')
        groups[kind][entity] = value
    return _card(key, title, basis, [
        _segment(kind, sum(values.values()), details=sorted(_ship_segments(values, participants),
                 key=lambda row:(-row['value'], row['label']))) for kind, values in groups.items()
    ], fields)


def build_battle_settlement(report, review, entity, catalog=None):
    """Build verified settlement charts and explicitly scoped observation fallbacks."""
    from .performance_evidence import _composition, _layout, _settlements
    from .ship_traits import _profiles
    from .single_battle_metrics import _unique_result

    output = {'entity_id':entity, 'cards':[]}
    roster, complete = _roster(report)
    if entity not in roster or report.get('framing_error') or report.get('multiview'):
        return output
    version = str(report.get('replay_version') or '').replace(',', '.')
    participants = {row['entity_id']:row for row in review.get('participants') or [] if row.get('entity_id') in roster}
    if version not in (OLD, CURRENT) or entity not in participants:
        return output
    rows = {ship:_settlements(report, version, participant) for ship, participant in roster.items()}
    by_id = (catalog or {}).get('ships', catalog or {})
    profiles = _profiles(version)
    ship_classes = {str(row['ship_id']):by_id.get(str(row['ship_id']), {}) | profiles.get(str(row['ship_id']), {})
                    for row in participants.values()}
    team = roster[entity]['teamId']
    allies = [ship for ship, row in roster.items() if row['teamId'] == team]
    enemies = {ship for ship, row in roster.items() if row['teamId'] != team}

    def settled(ship, key):
        samples = rows[ship] if version == CURRENT else [row.get('battle_metrics') or {} for row in rows[ship]]
        return _settled_number(samples, key)

    def potential(ship):
        raw = _unique_result(rows[ship], 'contribution') or {}
        values = raw.get('agro_art'), raw.get('agro_tpd')
        return sum(values) if all(_valid_amount(amount) for amount in values) else None

    cards = []
    if complete:
        cards.extend((
            _share_card('team_damage_share', '团队输出占比', allies, entity,
                        lambda ship: settled(ship, 'damage'), ['playersPublicInfo.damage']),
            _share_card('team_potential_share', '团队潜在伤害占比', allies, entity,
                        potential, ['contribution.agro_art', 'contribution.agro_tpd']),
            _share_card('team_scouting_share', '团队侦察伤害占比', allies, entity,
                        lambda ship: settled(ship, 'scouting_damage'), ['playersPublicInfo.scouting_damage']),
        ))
    outgoing = _target_amounts(rows[entity], 'damage', settled(entity, 'damage'), enemies)
    scouting = _target_amounts(rows[entity], 'scouting_damage', settled(entity, 'scouting_damage'), enemies)
    received = {} if complete else None
    for enemy in sorted(enemies) if complete else ():
        target_amounts = _target_amounts(rows[enemy], 'damage', settled(enemy, 'damage'), set(allies))
        if target_amounts is None:
            received = None
            break
        if entity in target_amounts:
            received[enemy] = target_amounts[entity]

    observed_out, observed_in = defaultdict(float), defaultdict(float)
    for hit in review.get('damage_events') or []:
        amount, actor, target = hit.get('amount'), hit.get('actor'), hit.get('target')
        if not _valid_amount(amount) or amount <= 0:
            continue
        if actor == entity and target in enemies:
            observed_out[target] += amount
        if target == entity and actor != entity:
            observed_in[actor if actor in enemies else None] += amount

    if rows[entity]:
        dealt_fields, received_fields = _layout(version)
        source_key = 'received_damage_by_field' if version == CURRENT else 'damage_by_field'
        for direction, key, title, fields in (
                ('dealt','dealt_damage_by_field','造成伤害类型',dealt_fields),
                ('received',source_key,'受到伤害类型',received_fields)):
            fact = _composition(rows[entity], fields, key, direction, entity, participants[entity]['ship'],
                                settled(entity, 'damage'), sum(received.values()) if received is not None else None)
            details = (fact or {}).get('details') or {}
            denominator = details.get('denominator')
            if not _valid_amount(denominator):
                continue
            basis = '按赛后总输出及伤害字段结算' if direction == 'dealt' else '按已核对的承伤分类字段结算'
            segments = [_segment(row['label'], row['subtotal']) for row in details['support']]
            cards.append(_card(direction+'_damage_types', title, basis, segments, [key], total=denominator))
        potential_split = _unique_result(rows[entity], 'contribution') or {}
        if potential(entity) is not None:
            cards.append(_card('potential_types', '潜在伤害来源', '赛后结算的炮弹与鱼雷潜在伤害',
                               [_segment('炮弹', potential_split['agro_art']), _segment('鱼雷', potential_split['agro_tpd'])],
                               ['contribution.agro_art', 'contribution.agro_tpd']))

    for key, title, class_title, verified, observed, settled_basis in (
            ('dealt_targets', '伤害目标', '造成伤害的目标舰种', outgoing, observed_out, '逐舰结算与本舰输出总量核对'),
            ('received_sources', '承伤来源', '受到伤害的来源舰种', received, observed_in, '按敌方逐舰结算反查本舰承伤'),
            ('scouting_targets', '侦察伤害目标', '侦察伤害的目标舰种', scouting, {}, '逐舰结算与本舰侦察伤害总量核对')):
        amounts = verified if verified is not None else observed
        if not amounts:
            continue
        basis = settled_basis if verified is not None else '仅为本视角已记录的伤害回调'
        fields = ['target_results.' + ('scouting_damage' if key.startswith('scouting') else 'damage')]
        if verified is None:
            fields = ['ordinary.observed_damage' if version == CURRENT else 'statistics.damage_events']
        cards.extend((_card(key, title, basis, _ship_segments(amounts, participants), fields),
                      _ship_class_cards(key+'_by_class', class_title, amounts, participants, ship_classes, basis, fields)))
    output['cards'] = [card for card in cards if card is not None]
    return output

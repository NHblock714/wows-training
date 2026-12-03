"""Shared battle overview facts projected to the bounded report request."""
from bisect import bisect_left

TREND_KIND = 'replay_battle_trend'
BREAKDOWN_KIND = 'replay_settlement_breakdown'
TREND_METRICS = ('score_diff', 'hp_pct_diff', 'hp_diff')
_MAX_TREND_POINTS = 30
_MAX_TURNS = 8
_SAMPLE_FIELDS = ('clock', 'scores', 'hp', 'observed_hp', 'max_hp', 'hp_pct', 'hp_known', 'ship_counts', *TREND_METRICS)
_ESTIMATE_FIELDS = ('estimated_hp', 'estimated_hp_diff', 'estimated_hp_assumed', 'estimated_hp_carried')


def _trend_points(samples, turns, *, legacy=False, include_estimates=True):
    if not samples:
        return []
    clocks = [sample['clock'] for sample in samples]
    selected = {0, len(samples) - 1}
    for turn in turns:
        for clock in (turn['before_clock'], turn['clock']):
            if clock is not None:
                index = bisect_left(clocks, clock)
                if index < len(clocks) and clocks[index] == clock:
                    selected.add(index)
    # Keep the first/last actually comparable readings for each line even when
    # there are too few verified HP values for regular sampling to include them.
    for metric in TREND_METRICS:
        observed = [index for index, row in enumerate(samples) if row[metric] is not None]
        if observed:
            selected.update((observed[0], observed[-1]))
    if not legacy:
        for side in (0, 1):
            partial = [index for index, row in enumerate(samples)
                       if row['observed_hp'][side] is not None and row['hp'][side] is None]
            if partial:
                selected.update((partial[0], partial[-1]))
    pool = [index for index in range(len(samples)) if index not in selected]
    budget = _MAX_TREND_POINTS - len(selected)
    count = min(budget, len(pool))
    if count:
        selected.update(pool[round(i * (len(pool) - 1) / max(1, count - 1))] for i in range(count))
    previous = 0
    points = []
    for index in sorted(selected):
        sample = samples[index]
        row = {key: sample[key] for key in _SAMPLE_FIELDS}
        if legacy:
            row.pop('observed_hp')
        elif (include_estimates and sample.get('estimated_hp_diff') is not None
              and any((*sample['estimated_hp_assumed'], *sample['estimated_hp_carried']))):
            row.update({key: sample[key] for key in _ESTIMATE_FIELDS})
        row['gap_metrics'] = [metric for metric in TREND_METRICS if any(
            sample[metric] is None for sample in samples[previous:index])]
        points.append(row)
        previous = index
    return points


def battle_trend_fact(report, review, focus_entity_id=None, *, legacy=False, include_estimates=True):
    from .battle_overview_data import build_battle_trend

    if report.get('framing_error') or report.get('status') == 'failed':
        return None
    trend = build_battle_trend(report, review, focus_entity_id)
    samples = trend['samples']
    hp_field = 'hp' if legacy else 'observed_hp'
    opening_hp = trend['opening_hp']
    if ((legacy or not any(value is not None for value in opening_hp))
            and not any(any(value is not None for value in (*row['scores'], *row[hp_field])) for row in samples)):
        return None
    turns = trend['turns'][:_MAX_TURNS]
    labels = trend['team_labels']
    text = (f'战局走势按{labels[0]}减{labels[1]}记录比分、剩余血量百分比差与实际总血量差。'
            '对齐候选转折前后的读数与场上事件。血量覆盖不足时，队伍总血量和差值留空，可参考各队已观测小计。')
    points = _trend_points(samples, turns, legacy=legacy, include_estimates=include_estimates)
    if any('estimated_hp' in point for point in points):
        text += '估算血量和差值仅供定位回看片段。'
    source_fields = trend['source_fields']
    if legacy and 'combat.ships.samples.hp' not in source_fields:
        source_fields = [field for field in source_fields if field != 'roster.maxHealth']
    details = {'teams': trend['teams'], 'team_labels': labels, 'duration_sec': trend['duration'],
               'sample_count': len(samples), 'samples': points,
               'turns': turns, 'source_fields': source_fields}
    if not legacy:
        details['opening_hp'] = opening_hp
    return dict(kind=TREND_KIND, text=text, entity_ids=[focus_entity_id] if focus_entity_id is not None else [],
                clock_start=samples[0]['clock'] if samples else None,
                clock_end=samples[-1]['clock'] if samples else None, details=details)


def settlement_breakdown_fact(report, review, focus_entity_id, catalog=None):
    from .battle_overview_data import build_battle_settlement

    if focus_entity_id is None or report.get('framing_error') or report.get('status') == 'failed':
        return None
    settlement = build_battle_settlement(report, review, focus_entity_id, catalog)
    cards = []
    for card in (settlement or {}).get('cards', ()):
        segments = [{key: segment[key] for key in ('label', 'value', 'entity_id') if key in segment}
                    for segment in card['segments'][:16]]
        if segments:
            fields = ('total', 'unit', 'basis', 'source_fields', 'numerator', 'denominator', 'share')
            cards.append({'metric': card['id'], 'label': card['title'], 'segments': segments,
                          **{key: card[key] for key in fields if key in card}})
    if not cards:
        return None
    focus = next((p for p in review['participants'] if p['entity_id'] == focus_entity_id), {})
    return dict(kind=BREAKDOWN_KIND,
                text=f"{focus.get('ship', '复盘舰')}的结算拆分按项目各自的分母和覆盖范围解读。",
                entity_ids=[focus_entity_id], clock_start=None, clock_end=None,
                details={'ship_name': focus.get('ship'), 'support': cards[:12]})

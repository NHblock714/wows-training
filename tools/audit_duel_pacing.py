"""Run deterministic mirrored conquest matches and report observed tabletop pacing."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean, median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from wows_training.duel_engine import CATALOG, DEFAULT_SHIPS, DuelGame, RULES_VERSION
from wows_training.duel_match import DEFAULT_MATCH, HP_OPTIONS, TURN_TIME_SECONDS


SURFACE = ('daring', 'dusk', 'meridian', 'reef', 'dawn', 'ship_4179572688')
COMBINED = ('wake', 'tide', 'reef', 'dawn', 'ship_4179605200', 'ship_4074157872')
CONSUMABLES = {'radar', 'hydro', 'smoke', 'fuel_smoke', 'creeping_smoke', 'short_smoke',
               'engine_boost', 'repair_party', 'specialized_repair', 'torpedo_reload', 'gun_reload',
               'hull_dcp', 'hull_fighter', 'precision_spotter', 'auxiliary_support', 'sub_surveillance',
               'hydrophone', 'air_smoke', 'pooled_repair', 'pooled_smoke_short', 'pooled_smoke_long'}


def play(seed, first, lineup, hp, grades=('白', '白')):
    loadouts = tuple({key: {'name': CATALOG[key].name, 'rarity': grade} for key in lineup} for grade in grades)
    game = DuelGame(seed=seed, first=first, lineups=(lineup, lineup), loadouts=loadouts, battle_mode='conquest',
                    config={'hp_percent': hp})
    counts = Counter()
    while game.phase != 'finished':
        if len(game.history) >= 1500:
            raise RuntimeError(f'Action budget exceeded at seed={seed}, first={first}')
        actor = game.actor
        action = game.bot_action()
        start = len(game._events)
        if action['type'] == 'attack':
            counts['flagship_shots' if action['target'] == 'flagship' else 'ship_shots'] += 1
        elif action['type'] == 'ability':
            counts['equipment'] += 1
            counts['consumable_uses'] += int(action['ability'] in CONSUMABLES)
        elif action['type'] == 'end':
            counts['turns'] += 1
            counts['sorties'] += int('contest' in action)
            owner = game._players[actor]
            counts['early_empty_ends'] += int(owner.turns <= 3 and not owner.board)
        game.apply(actor, action)
        for event in game._events[start:]:
            if event['type'] == 'conquest' and '点接敌' in event['text']:
                counts['objective_clashes'] += 1
            if (event['type'] == 'hit' and event['seat'] != event.get('target_seat')
                    and event.get('target') != 'flagship' and event.get('actual_damage', 0) > 0):
                counts['hits_on_ships'] += 1
            if event.get('key') == 'flagship_lost':
                counts['flagship_losses'] += 1
            if event.get('duration_remaining') is not None and event.get('key', '').startswith('timed_'):
                counts['timed_windows_spent'] += 1
    return dict(seed=seed, first=first, winner=game.winner, reason=game.victory_reason,
                actions=len(game.history), counts=counts)


def summarize(runs):
    metrics = ('ship_shots', 'flagship_shots', 'equipment', 'consumable_uses', 'timed_windows_spent',
               'objective_clashes', 'sorties', 'hits_on_ships', 'flagship_losses', 'early_empty_ends')
    return dict(games=len(runs), first_wins=sum(r['winner'] == r['first'] for r in runs),
                results=Counter(r['reason'] for r in runs),
                median_actions=median(r['actions'] for r in runs),
                median_turns=median(r['counts']['turns'] for r in runs),
                average={k: round(mean(r['counts'][k] for r in runs), 2) for k in metrics})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seeds', type=int, default=12)
    parser.add_argument('--start', type=int, default=100)
    parser.add_argument('--hp', type=int, choices=HP_OPTIONS, default=DEFAULT_MATCH.hp_percent)
    parser.add_argument('--fleet', choices=('standard', 'surface', 'combined'), default='standard')
    parser.add_argument('--grades', default='白白', help='Two seat grades, e.g. 红白')
    parser.add_argument('--output', type=Path, help='Also write individual results to this JSON file')
    args = parser.parse_args()
    if args.seeds <= 0:
        parser.error('--seeds must be positive')
    if len(args.grades) != 2 or any(g not in '白绿蓝紫金红' for g in args.grades):
        parser.error('--grades must contain two supported grades')
    fleet = {'standard': DEFAULT_SHIPS, 'surface': SURFACE, 'combined': COMBINED}[args.fleet]
    runs = [play(seed, first, fleet, args.hp, args.grades) for seed in range(args.start, args.start + args.seeds)
            for first in (0, 1)]
    summary = dict(rules=RULES_VERSION, seconds=TURN_TIME_SECONDS, hp=args.hp, lineup=fleet, grades=args.grades,
                   **summarize(runs))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.output:
        args.output.write_text(json.dumps(dict(summary=summary, runs=runs), ensure_ascii=False, indent=2)
                               + '\n', encoding='utf8')

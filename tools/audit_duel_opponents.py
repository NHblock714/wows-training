"""Compare decision policies on identical decks, or test the actual solo exercise presets."""
import argparse
from collections import Counter
from itertools import combinations
import json
import os
from pathlib import Path

from audit_duel_pacing import COMBINED, DEFAULT_SHIPS, SURFACE
from wows_training.duel_engine import CATALOG, DuelGame, RULES_VERSION
from wows_training.duel_match import DEFAULT_MATCH
from wows_training.duel_opponents import DIFFICULTIES, EXERCISE_FLEETS


def run(start, seeds):
    groups = []
    for name, fleet in (('standard', DEFAULT_SHIPS), ('surface', SURFACE), ('combined', COMBINED)):
        for pair in combinations(DIFFICULTIES, 2):
            results, actions = Counter(), {level: Counter() for level in pair}
            for seed in range(start,start+seeds):
                for first in (0,1):
                    for levels in (pair,pair[::-1]):
                        game = DuelGame(seed=seed, first=first, lineups=(fleet,fleet), battle_mode='conquest')
                        while game.phase != 'finished':
                            if len(game.history) >= 1500:
                                raise RuntimeError(f'Action limit reached in {name}, {seed}, {levels}')
                            seat = game.actor
                            move = game.bot_action(levels[seat])
                            key = 'sortie' if 'contest' in move else move.get('ability', move['type'])
                            actions[levels[seat]][key] += 1
                            game.apply(seat,move)
                        results['draw' if game.winner=='draw' else levels[game.winner]] += 1
            groups.append(dict(fleet=name, opponents=pair, outcomes=results, actions=actions))
    return dict(rules=RULES_VERSION, first_seed=start, seeds=seeds, games=seeds*4*len(groups), groups=groups)


def run_exercises(start, seeds):
    """Hold the player's fleet and standard policy fixed. Alternate the first seat on each chart."""
    reference = EXERCISE_FLEETS['standard']
    lineup = tuple(key for key, grade in reference.ships)
    grades = {key: dict(name=CATALOG[key].name, rarity=grade) for key, grade in reference.ships}
    groups = []
    for level in DIFFICULTIES:
        results, skills = Counter(), Counter()
        for seed in range(start, start + seeds):
            for first in (0, 1):
                game = DuelGame(seed=seed, first=first, battle_mode='conquest', sector_battle=True,
                                config=DEFAULT_MATCH, loadouts=(grades, None), lineups=(lineup, None),
                                achievements=(reference.honors, None), solo_difficulty=level)
                while game.phase != 'finished':
                    if len(game.history) >= 1500:
                        raise RuntimeError(f'Action limit reached in {level}, {seed}, {first}')
                    seat = game.actor
                    move = game.bot_action()
                    if seat == 1 and move['type'] in ('play', 'set'):
                        card = next(c.spec for c in game._players[seat].hand if c.uid == move['card'])
                        if card.kind != 'ship':
                            skills[card.kind] += 1
                    game.apply(seat, move)
                results['draw' if game.winner == 'draw' else ('player', 'opponent')[game.winner]] += 1
        groups.append(dict(fleet='solo', opponents=('player', level), outcomes=results, skills_played=skills))
    return dict(rules=RULES_VERSION, config=DEFAULT_MATCH.as_dict(), sector_battle=True, player_policy='standard',
                python_hash_seed=os.environ.get('PYTHONHASHSEED'),
                first_seed=start, seeds=seeds, games=seeds*2*len(groups), groups=groups)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start',type=int,default=730)
    parser.add_argument('--seeds',type=int,default=8)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--exercises', action='store_true', help='Use the solo presets and the live sector rules.')
    args=parser.parse_args()
    if args.seeds<1:
        parser.error('--seeds must be positive')
    report=(run_exercises if args.exercises else run)(args.start,args.seeds)
    for row in report['groups']:
        print(row['fleet'],row['opponents'],dict(row['outcomes']))
        if 'skills_played' in row:
            print('  skills played or set:', dict(row['skills_played']))
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

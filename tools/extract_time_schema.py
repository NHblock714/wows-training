"""Extract static 15.9 client timer evidence without executing game modules."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_player_schema import decrypt_pyc, instruction_at, paired_class_code, walk_code, json_value


def trace_function(code, branches=False):
    pending, seen, result = [0], set(), []
    while pending:
        pc = pending.pop()
        if pc in seen:
            continue
        seen.add(pc)
        if len(seen) > 10000:
            raise ValueError('Unexpectedly large timer control-flow graph')
        row = instruction_at(code, pc)
        op, arg, following = row['opcode'], row['argument'], row['next']
        if op.startswith('<'):
            raise ValueError('Unsupported reachable opcode')
        if op in ('LOAD_ATTR', 'STORE_ATTR', 'LOAD_GLOBAL', 'LOAD_NAME', 'STORE_NAME'):
            row['symbol'] = code.co_names[arg]
        elif op in ('LOAD_FAST', 'STORE_FAST'):
            row['symbol'] = code.co_varnames[arg]
        elif op == 'LOAD_CONST':
            row['constant'] = json_value(code.co_consts[arg])
        result.append(row)
        if op in ('RETURN_VALUE', 'RAISE_VARARGS'):
            continue
        if op == 'JUMP_ABSOLUTE':
            pending.append(arg)
        elif op == 'JUMP_FORWARD':
            pending.append(following + arg)
        elif op in ('POP_JUMP_IF_TRUE', 'POP_JUMP_IF_FALSE', 'JUMP_IF_TRUE_OR_POP', 'JUMP_IF_FALSE_OR_POP'):
            if not branches:
                raise ValueError('Unexpected branch in pure timer getter')
            pending.extend((arg, following))
        else:
            pending.append(following)
    return result


def stage_constants(code):
    values, stack, trace, pc, visited = {'__name__': '<static>'}, [], [], 0, set()
    expected = {'INVALID', 'STARTED', 'COUNTDOWN', 'WAITING', 'END_BATTLE_IDLING'}
    while pc not in visited:
        visited.add(pc)
        item = instruction_at(code, pc)
        op, arg, pc = item['opcode'], item['argument'], item['next']
        if op in ('LOAD_NAME', 'STORE_NAME'):
            item['symbol'] = code.co_names[arg]
        elif op == 'LOAD_CONST':
            item['constant'] = json_value(code.co_consts[arg])
        trace.append(item)
        if op == 'JUMP_ABSOLUTE':
            pc = arg
        elif op == 'JUMP_FORWARD':
            pc += arg
        elif op == 'LOAD_NAME':
            stack.append(values[code.co_names[arg]])
        elif op == 'LOAD_CONST':
            stack.append(code.co_consts[arg])
        elif op == 'STORE_NAME':
            values[code.co_names[arg]] = stack.pop()
            if expected <= values.keys():
                return {name: values[name] for name in sorted(expected)}, trace
        else:
            raise ValueError(f'Unexpected stage declaration opcode {op}')
    raise ValueError('Stage declaration loop')


def extract_schema(scripts_zip, entity_def):
    scripts_zip, entity_def = Path(scripts_zip), Path(entity_def)
    member_names = ['scripts/BattleLogic.pyc', 'scripts/shared_constants/m5029a0d8.pyc',
                    'scripts/mce1996ad/med7c97d2.pyc', 'scripts/m4984e1e0/m60dda82c.pyc']
    sources, codes = [], {}
    with zipfile.ZipFile(scripts_zip) as archive:
        for member in member_names:
            raw = archive.read(member)
            code, meta = decrypt_pyc(raw)
            codes[member] = code
            sources.append({'member': member, 'sha256': hashlib.sha256(raw).hexdigest(),
                            'marshal_sha256': meta['marshal_sha256'], 'length': len(raw)})
    enum_path, enum_code = paired_class_code(codes[member_names[1]], 'CLIENT_BATTLE_STATE')
    values, enum_trace = stage_constants(enum_code)
    getters = [(p, c) for p, c in walk_code(codes[member_names[0]]) if c.co_names == ('duration', 'timeLeft')]
    if len(getters) != 1:
        raise ValueError('Expected a unique BattleLogic elapsed getter')
    get_path, get_code = getters[0]
    get_trace = trace_function(get_code)
    normalized = [(i['opcode'], i.get('symbol')) for i in get_trace if i['opcode'] not in ('JUMP_FORWARD', 'JUMP_ABSOLUTE')]
    if normalized != [('LOAD_FAST', 'self'), ('LOAD_ATTR', 'duration'), ('LOAD_FAST', 'self'), ('LOAD_ATTR', 'timeLeft'), ('BINARY_SUBTRACT', None), ('RETURN_VALUE', None)]:
        raise ValueError('BattleLogic time formula changed')
    stage_setters = [(p, c) for p, c in walk_code(codes[member_names[0]])
                     if 'CLIENT_BATTLE_STATE' in c.co_names and 'onBattleStageChanged' in c.co_names]
    if len(stage_setters) != 1:
        raise ValueError('Expected a unique BattleLogic client-stage setter')
    setter_path, setter_code = stage_setters[0]
    timer_candidates = [(p, c) for p, c in walk_code(codes[member_names[3]])
                        if 'timeLeft' in c.co_names and 'getTime' in c.co_names and 'COUNTDOWN' in c.co_names]
    if len(timer_candidates) != 1:
        raise ValueError('Expected a unique UI battle timer update method')
    ui_path, ui_code = timer_candidates[0]
    component_evidence = []
    for path, code in walk_code(codes[member_names[2]]):
        if code.co_names in (('_battleLogic', 'timeLeft'), ('_battleLogic', 'battleStage'), ('BigWorld', 'time', 'startTimeStamp')):
            component_evidence.append({'path': path, 'names': list(code.co_names), 'instructions': trace_function(code)})
    xml = ET.fromstring(entity_def.read_bytes())
    properties = {}
    for name in ('duration', 'timeLeft', 'battleStage'):
        node = xml.find('./Properties/' + name)
        if node is None:
            raise ValueError(f'Missing transmitted property {name}')
        properties[name] = {'type': node.findtext('Type'), 'flags': node.findtext('Flags')}
    return {
        'schema_version': 1, 'status': 'statically_verified_client_timer', 'game_execution': False,
        'source_archive': str(scripts_zip.resolve()),
        'source_archive_sha256': hashlib.sha256(scripts_zip.read_bytes()).hexdigest(),
        'sources': sources, 'stage_values': values,
        'battle_elapsed_formula': 'duration - timeLeft',
        'battle_elapsed_applicable_stage': 'STARTED',
        'preparation_countdown_formula': 'timeLeft',
        'preparation_applicable_stage': 'COUNTDOWN',
        'end_idling_not_battle_elapsed': True,
        'wire_properties': properties,
        'entity_definition': {'path': str(entity_def.resolve()), 'sha256': hashlib.sha256(entity_def.read_bytes()).hexdigest()},
        'evidence': {
            'client_stage_enum': {'member': member_names[1], 'path': enum_path, 'instructions': enum_trace},
            'getTime': {'member': member_names[0], 'path': get_path, 'instructions': get_trace},
            'set_battleStage': {'member': member_names[0], 'path': setter_path, 'instructions': trace_function(setter_code)},
            'UI_updateBattleData': {'member': member_names[3], 'path': ui_path, 'instructions': trace_function(ui_code, branches=True)},
            'BattleTimeComponent': {'member': member_names[2], 'methods': component_evidence},
        },
        'limitations': [
            'BattleDefinitions.BattleStage is a separate enum and must not label client battleStage.',
            'duration changes from preparation duration to battle limit; it is not the result duration.',
            'UINT16 timer properties are integer-second observations, not subsecond precision.',
            'BigWorld.time(), replay packet clock, and raw server timestamps have no verified shared origin here.',
            'No timer values may be synthesized from final duration_sec or final packet timestamp.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scripts-zip', type=Path, required=True)
    parser.add_argument('--entity-def', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data = extract_schema(args.scripts_zip, args.entity_def)
    data['extractor_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output), 'stage_values': data['stage_values']}))


if __name__ == '__main__':
    main()

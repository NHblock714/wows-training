"""Statically bind native BigWorld unit exports to values and client usage.

Reads PE sections, unwind function boundaries, RIP-relative registrations and
portable Python 2 code objects. It never loads the PE or executes game code.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import sys
import zipfile

import capstone
from capstone import x86
import pefile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_player_schema import decrypt_pyc, instruction_at, walk_code
from extract_time_schema import trace_function


CLIENT_VERSION = '15.9.0.13357625'
EXPORTS = ('BW_TO_BALLISTIC', 'BALLISTIC_TO_BW', 'BW_TO_SHIP', 'SHIP_TO_BW')


class NativeImage:
    def __init__(self, path):
        self.path = Path(path)
        self.raw = self.path.read_bytes()
        self.pe = pefile.PE(data=self.raw, fast_load=True)
        if self.pe.FILE_HEADER.Machine != 0x8664:
            raise ValueError('Expected x86-64 client image')
        self.pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_EXCEPTION'],
                                                   pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        self.version_info = {}
        for group in getattr(self.pe, 'FileInfo', []):
            for info in group:
                if info.Key == b'StringFileInfo':
                    for table in info.StringTable:
                        self.version_info.update({k.decode('ascii'): v.decode('utf-8') for k, v in table.entries.items()
                                                  if k in (b'FileVersion', b'ProductVersion', b'OriginalFilename')})
        if self.version_info.get('ProductVersion', '').replace(',', '.') != CLIENT_VERSION:
            raise ValueError('PE ProductVersion does not match the reviewed client build')
        self.base = self.pe.OPTIONAL_HEADER.ImageBase
        self.bounds = sorted((e.struct.BeginAddress, e.struct.EndAddress) for e in self.pe.DIRECTORY_ENTRY_EXCEPTION)
        self.starts = [a for a, _ in self.bounds]
        self.dis = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
        self.dis.detail = True

    def cstring(self, rva):
        return self.pe.get_data(rva, 256).split(b'\0', 1)[0].decode('ascii', errors='strict')

    def instructions(self, rva, size=None):
        if size is None:
            index = bisect_right(self.starts, rva) - 1
            if index < 0 or not self.bounds[index][0] <= rva < self.bounds[index][1]:
                raise ValueError(f'No unwind function for RVA {rva:x}')
            rva, end = self.bounds[index]
            size = end - rva
        return list(self.dis.disasm(self.pe.get_data(rva, size), self.base + rva))

    def rip_target(self, ins, operand):
        if operand.type != x86.X86_OP_MEM or operand.mem.base != x86.X86_REG_RIP:
            raise ValueError('Expected RIP-relative memory operand')
        return ins.address + ins.size + operand.mem.disp - self.base

    def serialize(self, instructions):
        return [{'rva': hex(i.address - self.base), 'file_offset': hex(self.pe.get_offset_from_rva(i.address - self.base)),
                 'bytes': i.bytes.hex(), 'mnemonic': i.mnemonic, 'operands': i.op_str} for i in instructions]

    def named_rip_lea(self, name):
        literal = name.encode('ascii') + b'\0'
        offset = self.raw.find(literal)
        if offset < 0 or self.raw.find(literal, offset + 1) >= 0:
            raise ValueError(f'Expected a unique native export name {name}')
        target = self.pe.get_rva_from_offset(offset)
        matches = []
        pattern = re.compile(rb'[\x48\x4c]\x8d[\x05\x0d\x15\x1d\x25\x2d\x35\x3d].{4}', re.DOTALL)
        for section in self.pe.sections:
            if not section.Characteristics & 0x20000000:
                continue
            for match in pattern.finditer(section.get_data()):
                rva = section.VirtualAddress + match.start()
                if rva + 7 + struct.unpack_from('<i', match.group(), 3)[0] == target:
                    matches.append(rva)
        if len(matches) != 1:
            raise ValueError(f'Expected one export-name RIP reference for {name}: {matches}')
        return target, matches[0]

    def native_constant(self, name):
        name_rva, reference = self.named_rip_lea(name)
        init = self.instructions(reference)
        stores = {}
        for left, right in zip(init, init[1:]):
            if (left.mnemonic == 'lea' and left.operands[0].type == x86.X86_OP_REG
                    and left.operands[0].reg == x86.X86_REG_RAX and left.operands[1].type == x86.X86_OP_MEM
                    and left.operands[1].mem.base == x86.X86_REG_RIP
                    and right.mnemonic == 'mov' and right.operands[0].type == x86.X86_OP_MEM
                    and right.operands[0].mem.base == x86.X86_REG_RIP
                    and right.operands[1].type == x86.X86_OP_REG and right.operands[1].reg == x86.X86_REG_RAX):
                stores[self.rip_target(right, right.operands[0])] = self.rip_target(left, left.operands[1])
        name_slots = [slot for slot, value in stores.items() if value == name_rva]
        if len(name_slots) != 1:
            raise ValueError('Export name is not stored into one descriptor')
        descriptor = name_slots[0] - 0x18
        if set(stores) != {descriptor, descriptor + 0x10, descriptor + 0x18, descriptor + 0x20}:
            raise ValueError('Native constant descriptor layout changed')
        if self.cstring(stores[descriptor + 0x10]) != 'BigWorld':
            raise ValueError('Constant is not registered on BigWorld')
        constructor_refs = [i for i in init if i.mnemonic == 'lea' and i.operands[0].type == x86.X86_OP_REG
                            and i.operands[0].reg == x86.X86_REG_R8 and i.operands[1].type == x86.X86_OP_MEM
                            and i.operands[1].mem.base == x86.X86_REG_RIP and self.rip_target(i, i.operands[1]) == descriptor]
        if len(constructor_refs) != 1:
            raise ValueError('Descriptor is not passed to initializer registration')
        vtable, getter = stores[descriptor], stores[descriptor + 0x20]
        vtable_entries = struct.unpack('<3Q', self.pe.get_data(vtable, 24))
        registration_method = vtable_entries[1] - self.base
        getter_dispatch = vtable_entries[2] - self.base
        dispatcher = self.instructions(getter_dispatch, 4)
        if len(dispatcher) != 1 or dispatcher[0].mnemonic != 'jmp':
            raise ValueError('Unexpected native getter dispatcher')
        operand = dispatcher[0].operands[0]
        if operand.type != x86.X86_OP_MEM or operand.mem.base != x86.X86_REG_RCX or operand.mem.disp != 0x20:
            raise ValueError('Getter dispatcher does not read descriptor callback')
        getter_code = self.instructions(getter, 13)
        if len(getter_code) != 2 or getter_code[0].mnemonic != 'movsd' or getter_code[1].mnemonic != 'jmp':
            raise ValueError('Native constant getter is not a literal double wrapper')
        first = getter_code[0]
        if first.operands[0].reg != x86.X86_REG_XMM0:
            raise ValueError('Native value is not the first double argument')
        literal_rva = self.rip_target(first, first.operands[1])
        literal_bytes = self.pe.get_data(literal_rva, 8)
        value = struct.unpack('<d', literal_bytes)[0]
        if not math.isfinite(value) or value <= 0:
            raise ValueError('Invalid native distance constant')
        if getter_code[1].operands[0].type != x86.X86_OP_IMM:
            raise ValueError('Unknown native float construction target')
        float_constructor = getter_code[1].operands[0].imm - self.base
        return {
            'value': value, 'value_type': 'Python float from native IEEE754 binary64 literal',
            'module': 'BigWorld', 'export_name': name,
            'name_rva': hex(name_rva), 'name_file_offset': hex(self.pe.get_offset_from_rva(name_rva)),
            'initializer_rva': hex(init[0].address - self.base), 'descriptor_rva': hex(descriptor),
            'descriptor_fields': {hex(slot - descriptor): hex(value) for slot, value in stores.items()},
            'vtable_rva': hex(vtable), 'registration_method_rva': hex(registration_method),
            'getter_dispatch_rva': hex(getter_dispatch), 'getter_rva': hex(getter),
            'literal_rva': hex(literal_rva), 'literal_file_offset': hex(self.pe.get_offset_from_rva(literal_rva)),
            'literal_bytes_le': literal_bytes.hex(), 'float_constructor_rva': hex(float_constructor),
            'initializer_instructions': self.serialize(init),
            'getter_dispatch_instructions': self.serialize(dispatcher),
            'getter_instructions': self.serialize(getter_code),
        }

    def float_evidence(self, rva):
        instructions = self.instructions(rva)
        type_rva = None
        for left, right in zip(instructions, instructions[1:]):
            if (left.mnemonic == 'lea' and left.operands[0].type == x86.X86_OP_REG and left.operands[0].reg == x86.X86_REG_RAX
                    and left.operands[1].type == x86.X86_OP_MEM and left.operands[1].mem.base == x86.X86_REG_RIP
                    and right.mnemonic == 'mov' and right.op_str == 'qword ptr [rdx + 8], rax'):
                candidate = self.rip_target(left, left.operands[1])
                pointer = struct.unpack('<Q', self.pe.get_data(candidate + 0x18, 8))[0] - self.base
                if self.cstring(pointer) == 'float':
                    type_rva = candidate
                    break
        if type_rva is None or not any(i.mnemonic == 'movaps' and i.op_str == 'xmm6, xmm0' for i in instructions):
            raise ValueError('Float wrapper argument/type chain is not confirmed')
        if not any(i.mnemonic == 'movsd' and i.op_str == 'qword ptr [rdx + 0x10], xmm6' for i in instructions):
            raise ValueError('Float wrapper does not preserve the exported double')
        return {'rva': hex(rva), 'python_type_object_rva': hex(type_rva), 'python_type_name': 'float',
                'python_type_header_bytes': self.pe.get_data(type_rva, 48).hex(), 'instructions': self.serialize(instructions)}


def python_evidence(scripts_zip):
    sources, evidence = [], {}
    members = ['scripts/md27242e4.pyc', 'scripts/m21b78e76.pyc',
               'scripts/mcb5884c1/parameters/ParameterUtils.pyc', 'scripts/mcb5884c1/StateSystem.pyc']
    with zipfile.ZipFile(scripts_zip) as archive:
        for member in members:
            raw = archive.read(member)
            code, meta = decrypt_pyc(raw)
            sources.append({'member': member, 'sha256': hashlib.sha256(raw).hexdigest(), 'marshal_sha256': meta['marshal_sha256']})
            if member == members[0]:
                records = []
                # The import bytecode binds all four symbols directly from BigWorld.
                for offset in range(31, 65, 3):
                    row = instruction_at(code, offset)
                    if row['opcode'] in ('IMPORT_NAME', 'IMPORT_FROM', 'STORE_NAME'):
                        row['symbol'] = code.co_names[row['argument']]
                    elif row['opcode'] == 'LOAD_CONST':
                        row['constant'] = code.co_consts[row['argument']]
                    records.append(row)
                if [r.get('symbol') for r in records if r['opcode'] == 'IMPORT_FROM'] != list(EXPORTS):
                    raise ValueError('ConstantsShip native imports changed')
                if not any(r.get('symbol') == 'BigWorld' and r['opcode'] == 'IMPORT_NAME' for r in records):
                    raise ValueError('Native import module changed')
                const_index = code.co_consts.index(1000.0)
                name_index = code.co_names.index('KM_TO_M')
                pattern = b'\x64' + struct.pack('<H', const_index) + b'\x5a' + struct.pack('<H', name_index)
                if code.co_code.count(pattern) != 1:
                    raise ValueError('KM_TO_M literal binding is not unique')
                evidence['ConstantsShip_imports'] = {'member': member, 'instructions': records}
                evidence['KM_TO_M'] = {'member': member, 'value': 1000.0, 'constant_index': const_index,
                                       'assignment_offset': code.co_code.index(pattern), 'assignment_bytes': pattern.hex()}
            for path, function in walk_code(code):
                names = function.co_names
                key = None
                if names == ('BW_TO_BALLISTIC',):
                    key = 'world_to_ballistic_distance'
                elif names == ('BALLISTIC_TO_BW',):
                    key = 'ballistic_to_world_distance'
                elif member == members[2] and path != 'module' and 'BW_TO_BALLISTIC' in names:
                    key = 'parameter_world_distance_to_km' if 'roundUpDown' in names else 'parameter_km_to_world_distance'
                elif member == members[3] and 'distTo' in names and 'BW_TO_BALLISTIC' in names:
                    key = 'world_entity_position_distance_to_km'
                if key:
                    trace = trace_function(function, branches=True)
                    evidence[key] = {'member': member, 'code_path': path, 'names': list(names),
                                     'varnames': list(function.co_varnames), 'instructions': trace}
    if set(evidence) != {'ConstantsShip_imports', 'KM_TO_M', 'world_to_ballistic_distance', 'ballistic_to_world_distance',
                         'parameter_world_distance_to_km', 'parameter_km_to_world_distance', 'world_entity_position_distance_to_km'}:
        raise ValueError('Required independent world-distance uses are absent')
    patterns = {
        'world_to_ballistic_distance': [
            {'opcode': 'LOAD_FAST'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'BW_TO_BALLISTIC'},
            {'opcode': 'BINARY_MULTIPLY'}, {'opcode': 'RETURN_VALUE'}],
        'ballistic_to_world_distance': [
            {'opcode': 'LOAD_FAST'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'BALLISTIC_TO_BW'},
            {'opcode': 'BINARY_MULTIPLY'}, {'opcode': 'RETURN_VALUE'}],
        'parameter_world_distance_to_km': [
            {'opcode': 'LOAD_FAST'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'BW_TO_BALLISTIC'},
            {'opcode': 'BINARY_MULTIPLY'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'KM_TO_M'}, {'opcode': 'BINARY_DIVIDE'}],
        'parameter_km_to_world_distance': [
            {'opcode': 'LOAD_FAST'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'BW_TO_BALLISTIC'},
            {'opcode': 'BINARY_DIVIDE'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'KM_TO_M'}, {'opcode': 'BINARY_MULTIPLY'}],
        'world_entity_position_distance_to_km': [
            {'opcode': 'LOAD_ATTR', 'symbol': 'position'}, {'opcode': 'LOAD_ATTR', 'symbol': 'distTo'},
            {'opcode': 'LOAD_FAST'}, {'opcode': 'LOAD_ATTR', 'symbol': 'position'},
            {'opcode': 'CALL_FUNCTION', 'argument': 1}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'BW_TO_BALLISTIC'},
            {'opcode': 'BINARY_MULTIPLY'}, {'opcode': 'LOAD_GLOBAL', 'symbol': 'KM_TO_M'}, {'opcode': 'BINARY_DIVIDE'}],
    }
    for key, pattern in patterns.items():
        instructions = [row for row in evidence[key]['instructions'] if row['opcode'] not in ('JUMP_FORWARD', 'JUMP_ABSOLUTE')]
        matches = [instructions[i:i + len(pattern)] for i in range(len(instructions) - len(pattern) + 1)
                   if all(all(row.get(k) == value for k, value in specification.items())
                          for row, specification in zip(instructions[i:i + len(pattern)], pattern))]
        if len(matches) != 1:
            raise ValueError(f'Expected one verified conversion expression for {key}')
        evidence[key]['verified_expression_instructions'] = matches[0]
    return sources, evidence


def extract_units(executable, scripts_zip):
    image = NativeImage(executable)
    constants = {name: image.native_constant(name) for name in EXPORTS}
    constructors = {v['float_constructor_rva'] for v in constants.values()}
    registration_methods = {v['registration_method_rva'] for v in constants.values()}
    if len(constructors) != 1 or len(registration_methods) != 1:
        raise ValueError('Export bindings do not share one verified registration/float path')
    float_proof = image.float_evidence(int(next(iter(constructors)), 16))
    registration_rva = int(next(iter(registration_methods)), 16)
    registration = image.instructions(registration_rva)
    # This vtable method invokes the callback at virtual slot +0x10, then
    # registers its result using descriptor name at +0x18 in the module dict.
    required = [('lea', 'r15, [rcx + 0x10]'), ('mov', 'r14, rcx'),
                ('call', 'qword ptr [rdx + 0x10]'), ('add', 'r14, 0x18'),
                ('mov', 'rbp, qword ptr [r14]'), ('mov', 'r8, rdi'), ('mov', 'rcx, rbx')]
    if not all(any(i.mnemonic == mnemonic and i.op_str == operands for i in registration) for mnemonic, operands in required):
        raise ValueError('Native module/name/value registration chain changed')
    script_sources, script_proof = python_evidence(scripts_zip)
    if abs(constants['BW_TO_BALLISTIC']['value'] * constants['BALLISTIC_TO_BW']['value'] - 1.0) > 1e-6:
        raise ValueError('Ballistic reciprocal pair is inconsistent')
    if abs(constants['BW_TO_SHIP']['value'] * constants['SHIP_TO_BW']['value'] - 1.0) > 1e-6:
        raise ValueError('Ship reciprocal pair is inconsistent')
    if constants['BW_TO_BALLISTIC']['value'] != 30.0 or constants['BW_TO_SHIP']['value'] != 15.0:
        raise ValueError('Target build values differ from the reviewed unit model')
    mod_reference = Path(executable).parent.parent / 'res_mods' / 'PnFMods' / 'TTaroMinimap' / 'Main.py'
    supplementary = None
    if mod_reference.is_file():
        mod_bytes = mod_reference.read_bytes()
        lines = mod_bytes.decode('utf-8-sig').splitlines()
        assignments = [(i + 1, line) for i, line in enumerate(lines) if re.fullmatch(r'\s*KM_TO_BW\s*=\s*1000\.0\s*/\s*30\.0\s*', line)]
        if len(assignments) == 1:
            supplementary = {'classification': 'third_party_mod_supplementary_only', 'path': str(mod_reference.resolve()),
                             'sha256': hashlib.sha256(mod_bytes).hexdigest(),
                             'assignment_line': assignments[0][0], 'assignment_text': assignments[0][1],
                             'agreement': '1000 displayed metres / 30 agrees with primary native and client-GUI evidence'}
    return {
        'schema_version': 1, 'client_version': CLIENT_VERSION, 'game_execution': False,
        'executable': {'path': str(Path(executable).resolve()), 'sha256': hashlib.sha256(image.raw).hexdigest(),
                       'size_bytes': len(image.raw), 'build': '13357625', 'image_base': hex(image.base),
                       'pe_timestamp_raw': image.pe.FILE_HEADER.TimeDateStamp, 'version_info': image.version_info},
        'source_archive': str(Path(scripts_zip).resolve()),
        'source_archive_sha256': hashlib.sha256(Path(scripts_zip).read_bytes()).hexdigest(),
        'native_constants': constants,
        'native_registration_evidence': {'rva': hex(registration_rva), 'instructions': image.serialize(registration),
            'descriptor_layout': {'0x00': 'vtable', '0x10': 'module name', '0x18': 'export name', '0x20': 'value callback'}},
        'native_float_evidence': float_proof,
        'script_sources': script_sources, 'script_evidence': script_proof,
        'supplementary_mod_reference': supplementary,
        'verified': {'native_name_value_binding': True, 'native_python_float': True,
                     'client_world_position_distance_usage': True, 'kilometer_relation': True},
        'world_distance': {'meters_per_engine_unit': constants['BW_TO_BALLISTIC']['value'],
                           'native_export': 'BW_TO_BALLISTIC', 'km_to_m': script_proof['KM_TO_M']['value'],
                           'allowed_coordinate_kinds': ['world_position', 'map_extent', 'decoded_minimap_position'],
                           'definition': 'Client-displayed world distance: world position separation * BW_TO_BALLISTIC / KM_TO_M is kilometres.',
                           'inverse_policy': 'Divide by the verified forward scale; preserve the rounded native reciprocal only as evidence.'},
        'excluded_domains': ['ship_physics', 'ship_model_dimension', 'velocity', 'knots', 'projectile_simulation', 'raw_minimap_bits', 'pixels', 'normalized_map_coordinates'],
        'cross_checks': {'ballistic_reciprocal_product': constants['BW_TO_BALLISTIC']['value'] * constants['BALLISTIC_TO_BW']['value'],
                         'ship_reciprocal_product': constants['BW_TO_SHIP']['value'] * constants['SHIP_TO_BW']['value'],
                         '1000_display_meters_in_engine_units': 1000.0 / constants['BW_TO_BALLISTIC']['value']},
        'limitations': ['This is displayed gameplay distance, not geodetic Earth distance or a ship-model metre scale.',
                        'The 15-unit ship-physics domain and all time/velocity multipliers remain separate.',
                        'Decoded minimap distances must already be verified in world engine units; never multiply packed bits by this factor.',
                        'This scale does not calibrate a PNG viewport or prove a continuous/unseen trajectory.'],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--executable', type=Path, required=True)
    parser.add_argument('--scripts-zip', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = extract_units(args.executable, args.scripts_zip)
    result['extractor_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(args.output), 'constants': {k: v['value'] for k, v in result['native_constants'].items()}}))


if __name__ == '__main__':
    main()

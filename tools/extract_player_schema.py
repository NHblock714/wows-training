"""Inspect game bytecode as data; never import or execute game code.

The wrapper transform follows Monstrofil/wows-sandbox wows_decrypt.c.
https://github.com/Monstrofil/wows-sandbox/blob/master/wows_stubs/wows_decrypt.c
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import struct
import zipfile
import zlib

from xdis.unmarshal import VersionIndependentUnmarshaller
from xdis.opcodes import opcode_27


MAGIC = b"\x03\xf3\r\n"


class LosslessUnmarshaller(VersionIndependentUnmarshaller):
    """Preserve Python 2 binary strings that xdis otherwise decodes lossily."""

    def t_string(self, save_ref, bytes_for_s=False):
        data = self.fp.read(self.read_uint32())
        return self.r_ref(data if bytes_for_s else data.decode("latin1"), save_ref)


def load_marshaled(data):
    return LosslessUnmarshaller(io.BytesIO(data), 62211, True, {}).r_object()


def as_bytes(value):
    return value if isinstance(value, bytes) else value.encode("latin1")


def decrypt_pyc(data):
    """Return portable code objects, without native code conversion or execution."""
    if data[:4] != MAGIC:
        raise ValueError(f"Unsupported pyc magic: {data[:4].hex()}")
    outer = load_marshaled(data[8:])
    if outer.co_name != "Wargaming.net ! Lesta Studio":
        return outer, {"wrapper": "plain", "marshal_sha256": hashlib.sha256(data[8:]).hexdigest()}
    key = as_bytes(outer.co_code)
    encrypted = as_bytes(outer.co_consts[-1])
    stage1 = zlib.decompress(base64.b64decode(bytes(
        value ^ key[i % len(key)] for i, value in enumerate(encrypted)
    )))
    inner = load_marshaled(stage1)
    swap_map = inner.co_consts[8].co_consts[1]
    if len(swap_map) != 256 or set(swap_map.values()) != set(range(256)):
        raise ValueError("Expected a complete byte substitution permutation")
    transformed = bytearray()
    for value in key:
        value = swap_map[value] ^ 38
        transformed.append(((value & 126) | ((value >> 7) & 1) | ((value & 1) << 7)) ^ 89)
    stage3 = load_marshaled(bytes(reversed(transformed)))
    parts = as_bytes(stage3.co_code).split(b"<<<>>>")
    if len(parts) < 2:
        raise ValueError("Missing protected payload delimiter")
    final_marshaled = zlib.decompress(base64.b64decode(parts[1][::-1]))
    final = load_marshaled(final_marshaled)
    return final, {
        "wrapper": "wows_four_stage",
        "marshal_sha256": hashlib.sha256(final_marshaled).hexdigest(),
        "stage1_sha256": hashlib.sha256(stage1).hexdigest(),
        "swap_map": {str(k): v for k, v in swap_map.items()},
    }


def walk_code(code, path="module"):
    yield path, code
    for index, constant in enumerate(code.co_consts):
        if hasattr(constant, "co_code"):
            yield from walk_code(constant, f"{path}.co_consts[{index}]")


def instruction_at(code, offset):
    """Read one Python 2.7 instruction at a known control-flow boundary."""
    data = as_bytes(code.co_code)
    if not 0 <= offset < len(data):
        raise ValueError(f"Instruction offset outside code: {offset}")
    opcode = data[offset]
    argument = None
    end = offset + 1
    if opcode >= opcode_27.HAVE_ARGUMENT:
        if offset + 3 > len(data):
            raise ValueError("Truncated instruction argument")
        argument = struct.unpack_from("<H", data, offset + 1)[0]
        end += 2
    return {"offset": offset, "opcode": opcode_27.opname[opcode], "argument": argument, "next": end}


def json_value(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, tuple):
        return [json_value(x) for x in value]
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    if hasattr(value, "co_code"):
        return {"code_name": value.co_name, "code_sha256": hashlib.sha256(as_bytes(value.co_code)).hexdigest()}
    return value


def resolve_literal_assignments(code, seed=None):
    """Restricted static dataflow for literal declarations and set unions only.

    No IMPORT, CALL, MAKE_FUNCTION, BUILD_CLASS, native code conversion, or
    evaluation of game functions is supported. Unconditional jumps bypass
    unreachable obfuscator padding. Any other instruction fails closed.
    """
    values = {"__name__": "<static-inspection>"}
    values.update(seed or {})
    stack = []
    trace = []
    visited = set()
    pc = 0
    while pc not in visited:
        visited.add(pc)
        item = instruction_at(code, pc)
        name, arg, pc = item["opcode"], item["argument"], item["next"]
        if name in ("LOAD_NAME", "STORE_NAME", "LOAD_ATTR"):
            item["symbol"] = code.co_names[arg]
        if name == "LOAD_CONST":
            item["constant"] = json_value(code.co_consts[arg])
        trace.append(item)
        if name == "JUMP_ABSOLUTE":
            pc = arg
        elif name == "JUMP_FORWARD":
            pc += arg
        elif name == "LOAD_CONST":
            value = code.co_consts[arg]
            if hasattr(value, "co_code"):
                raise ValueError("Function construction is outside literal analysis")
            stack.append(value)
        elif name == "LOAD_NAME":
            stack.append(values[code.co_names[arg]])
        elif name == "STORE_NAME":
            values[code.co_names[arg]] = stack.pop()
        elif name == "LOAD_ATTR":
            namespace = stack.pop()
            if not isinstance(namespace, dict):
                raise ValueError("Only explicit static namespaces may be read")
            stack.append(namespace[code.co_names[arg]])
        elif name == "BUILD_SET":
            operands = stack[-arg:] if arg else []
            if arg:
                del stack[-arg:]
            stack.append(set(operands))
        elif name == "BINARY_OR":
            right, left = stack.pop(), stack.pop()
            if not isinstance(left, set) or not isinstance(right, set):
                raise ValueError("Only literal set union is supported")
            stack.append(left | right)
        elif name == "LOAD_LOCALS":
            stack.append(values)
        elif name == "RETURN_VALUE":
            if not stack or stack[-1] is not values:
                raise ValueError("Expected a class-local declaration result")
            return values, trace
        else:
            raise ValueError(f"Unsupported static declaration opcode: {name} at {item['offset']}")
    raise ValueError("Cycle found in static declaration control flow")


def paired_class_code(module, name):
    matches = []
    for index, constant in enumerate(module.co_consts[:-1]):
        following = module.co_consts[index + 1]
        if constant == name and hasattr(following, "co_code"):
            matches.append((f"module.co_consts[{index + 1}]", following))
    if len(matches) != 1:
        raise ValueError(f"Expected one class body following constant {name!r}")
    return matches[0]


def comprehension_trace(code):
    """Inspect one loop body without evaluating its iterable or function."""
    trace, visited, pc = [], set(), 0
    while pc not in visited:
        visited.add(pc)
        item = instruction_at(code, pc)
        trace.append(item)
        name, arg, pc = item["opcode"], item["argument"], item["next"]
        if name == "JUMP_ABSOLUTE":
            pc = arg
        elif name == "JUMP_FORWARD":
            pc += arg
        elif name == "RETURN_VALUE":
            break
        elif name not in {"BUILD_MAP", "LOAD_FAST", "FOR_ITER", "UNPACK_SEQUENCE", "STORE_FAST", "MAP_ADD"}:
            raise ValueError(f"Unexpected comprehension opcode {name}")
    return trace


def verify_sorted_enumeration(module):
    """Verify the exact local bytecode pattern creating numeric property IDs."""
    metapath, meta = paired_class_code(module, "_SharedInfoType")
    candidates = [(p, c) for p, c in walk_code(meta, metapath)
                  if {"sorted", "enumerate", "iteritems"}.issubset(c.co_names)
                  and "_numMemberMap" in c.co_consts and "_memberNumMap" in c.co_consts]
    if len(candidates) != 1:
        raise ValueError("Could not identify the schema metaclass method")
    path, method = candidates[0]
    data = as_bytes(method.co_code)
    def encoded(op, argument):
        return bytes([opcode_27.opmap[op]]) + struct.pack("<H", argument)
    prefix = encoded("LOAD_GLOBAL", method.co_names.index("enumerate")) + encoded("LOAD_GLOBAL", method.co_names.index("sorted"))
    offsets = [i for i in range(len(data)) if data.startswith(prefix, i)]
    if len(offsets) != 1:
        raise ValueError("Expected one enumerate(sorted(...)) construction")
    trace = []
    pc = offsets[0]
    expected = ["LOAD_GLOBAL", "LOAD_GLOBAL", "LOAD_FAST", "CALL_FUNCTION", "CALL_FUNCTION", "GET_ITER", "CALL_FUNCTION", "LOAD_FAST", "LOAD_CONST", "STORE_SUBSCR"]
    for expected_op in expected:
        ins = instruction_at(method, pc)
        jumped = set()
        while ins['opcode'] in ('JUMP_FORWARD', 'JUMP_ABSOLUTE'):
            if pc in jumped:
                raise ValueError('Jump cycle in numeric field declaration')
            jumped.add(pc)
            trace.append(ins)
            pc = ins['argument'] if ins['opcode'] == 'JUMP_ABSOLUTE' else ins['next'] + ins['argument']
            ins = instruction_at(method, pc)
        if ins["opcode"] != expected_op:
            raise ValueError(f"Schema mapping construction changed at {pc}")
        arg = ins["argument"]
        if expected_op == "LOAD_GLOBAL":
            ins["symbol"] = method.co_names[arg]
        elif expected_op == "LOAD_CONST":
            ins["constant"] = method.co_consts[arg]
            if ins["constant"] != "_numMemberMap":
                raise ValueError("Sorted enumeration does not target _numMemberMap")
        elif expected_op == "CALL_FUNCTION" and arg != 1:
            raise ValueError("Unexpected enumerate/sorted argument count")
        elif expected_op == "LOAD_FAST":
            ins["symbol"] = method.co_varnames[arg]
        trace.append(ins)
        pc = ins["next"]
    before = instruction_at(method, offsets[0] - 6)
    make = instruction_at(method, offsets[0] - 3)
    if before["opcode"] != "LOAD_CONST" or make["opcode"] != "MAKE_FUNCTION" or make["argument"] != 0:
        raise ValueError("Expected dict comprehension construction before enumeration")
    forward = method.co_consts[before["argument"]]
    forward_trace = comprehension_trace(forward)
    normalized = [(i["opcode"], i["argument"]) for i in forward_trace
                  if i["opcode"] not in {"JUMP_FORWARD", "JUMP_ABSOLUTE", "FOR_ITER"}]
    expected_forward = [("BUILD_MAP", 0), ("LOAD_FAST", 0), ("UNPACK_SEQUENCE", 2),
                        ("STORE_FAST", 1), ("STORE_FAST", 2), ("LOAD_FAST", 2),
                        ("LOAD_FAST", 1), ("MAP_ADD", 2)]
    if normalized != expected_forward:
        raise ValueError("Numeric map comprehension no longer maps index to name")
    return {
        "formula": "dict(enumerate(sorted(_SHARED_DATA)))",
        "inverse": "{name: numeric_id for numeric_id, name in _numMemberMap.items()}",
        "method_path": path,
        "method_names": list(method.co_names),
        "method_constants": [json_value(c) for c in method.co_consts],
        "construction_instructions": trace,
        "forward_comprehension": {
            "path": f"{path}.co_consts[{before['argument']}]",
            "varnames": list(forward.co_varnames),
            "instructions": forward_trace,
            "map_add_semantics": "Python 2 MAP_ADD pops key then value; local 1 is enumerated index and local 2 is field name",
        },
    }


def find_schema_module(archive):
    failures = []
    for member in archive.namelist():
        if not member.startswith("scripts/") or not member.endswith(".pyc"):
            continue
        try:
            code, _ = decrypt_pyc(archive.read(member))
        except Exception as exc:
            failures.append({"member": member, "error": type(exc).__name__})
            continue
        if {"_SharedInfoType", "ObserverSharedInfo", "BotSharedInfo", "PlayerSharedInfo"}.issubset(code.co_names):
            return member, failures
    raise ValueError("SharedInfo schema module not found")


def extract_schema(scripts_zip, schema_member=None):
    scripts_zip = Path(scripts_zip)
    with zipfile.ZipFile(scripts_zip) as archive:
        if schema_member is None:
            schema_member, discovery_failures = find_schema_module(archive)
        else:
            discovery_failures = []
        raw_constants = archive.read("scripts/SharedDataConstants.pyc")
        raw_schema = archive.read(schema_member)
        constants_module, constants_meta = decrypt_pyc(raw_constants)
        schema_module, schema_meta = decrypt_pyc(raw_schema)
    constants_path, constants_class = paired_class_code(constants_module, "SharedDataConstants")
    constants, constants_trace = resolve_literal_assignments(constants_class)
    algorithm = verify_sorted_enumeration(schema_module)
    mappings = {}
    for key, class_name in [("player", "PlayerSharedInfo"), ("bot", "BotSharedInfo"), ("observer", "ObserverSharedInfo")]:
        path, code = paired_class_code(schema_module, class_name)
        values, trace = resolve_literal_assignments(code, {"SharedDataConstants": constants})
        fields = values["_SHARED_DATA"]
        if not all(isinstance(v, str) and v.isascii() for v in fields):
            raise ValueError("Expected ASCII field names for Python 2 lexical ordering")
        ordered = sorted(fields)
        mappings[key] = {
            "class": class_name,
            "class_path": path,
            "count": len(ordered),
            "id_to_name": {str(i): name for i, name in enumerate(ordered)},
            "name_to_id": {name: i for i, name in enumerate(ordered)},
            "union_sources": [ins["symbol"] for ins in trace if ins["opcode"] == "LOAD_ATTR"],
            "declaration_instructions": trace,
        }
    source_records = []
    for member, raw, meta in [("scripts/SharedDataConstants.pyc", raw_constants, constants_meta), (schema_member, raw_schema, schema_meta)]:
        source_records.append({
            "member": member,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "length": len(raw),
            "magic_hex": raw[:4].hex(),
            "magic_int": 62211,
            "python_version": "2.7",
            "pyc_timestamp_raw": struct.unpack_from("<I", raw, 4)[0],
            "decryption": meta,
        })
    return {
        "schema_version": 1,
        "status": "statically_verified_client_schema",
        "game_execution": False,
        "source_archive": str(scripts_zip.resolve()),
        "source_archive_sha256": hashlib.sha256(scripts_zip.read_bytes()).hexdigest(),
        "decryption_reference": "https://github.com/Monstrofil/wows-sandbox/blob/master/wows_stubs/wows_decrypt.c",
        "sources": source_records,
        "discovery_failures_before_match": discovery_failures,
        "raw_constants": {
            "class_path": constants_path,
            "names": list(constants_class.co_names),
            "co_consts": [json_value(c) for c in constants_class.co_consts],
            "resolved": {k: json_value(v) for k, v in constants.items() if not k.startswith("__")},
            "declaration_instructions": constants_trace,
        },
        "mapping_generation_evidence": algorithm,
        "mappings": mappings,
        "limitations": [
            "Client schema evidence does not by itself validate every replay semantic field.",
            "PlayerInfoSerializer.pyc serializes lobby digest data; arena maps come from SharedInfo classes.",
            "No game bytecode or game module was executed or imported.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts-zip", type=Path, required=True)
    parser.add_argument("--schema-member", help="Optional exact archive member; otherwise discover by symbols")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = extract_schema(args.scripts_zip, args.schema_member)
    result["extractor_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "counts": {k: v["count"] for k, v in result["mappings"].items()}}, ensure_ascii=True))


if __name__ == "__main__":
    main()

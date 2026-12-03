"""Statically recover replay callback enums; never import or execute game code."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from extract_player_schema import decrypt_pyc, instruction_at, json_value, paired_class_code, as_bytes
from extract_geometry_schema import class_method, reachable_trace
from wows_training.container import read_replay
from wows_training.contracts import packet_frames
from wows_training.packets import decode_packet, UPSTREAM_URL

VERSION = "15.9.0.13357625"
MEMBERS = {
    "replay": "scripts/m91d40196.pyc",
    "camera": "scripts/ma02187ae/__init__.pyc",
    "weapon": "scripts/WeaponType.pyc",
    "locks": "scripts/Components/__init__.pyc",
    "targeting": "scripts/mebe99ae5.pyc",
    "client_components": "scripts/m281c1651/__init__.pyc",
    "movement": "scripts/m409aeeb8.pyc",
    "generators": "scripts/ConstantsUtils.pyc",
}


@dataclass
class Ref:
    name: str


@dataclass
class EnumCursor:
    value: int
    step: int = 1


def digest(data):
    return hashlib.sha256(data).hexdigest()


def declaration_prefix(code, stop_name: str, generators=False):
    """Bounded literal/symbolic dataflow up to a requested declaration.

Imports/calls become inert references. Only the already verified enum-next
pattern is represented by a local integer cursor. No game callable is run.
Conditional branches must have a literal condition.
"""
    values = {"__name__": "<static-inspection>"}
    stack, trace, visited = [], [], set()
    pc = 0
    for _ in range(20000):
        if pc in visited:
            raise ValueError("Declaration cycle before requested field")
        visited.add(pc)
        item = instruction_at(code, pc)
        op, arg, pc = item["opcode"], item["argument"], item["next"]
        if op in ("LOAD_NAME", "LOAD_GLOBAL", "STORE_NAME", "IMPORT_NAME", "IMPORT_FROM", "LOAD_ATTR"):
            item["symbol"] = code.co_names[arg]
        if op == "LOAD_CONST":
            item["constant"] = json_value(code.co_consts[arg])
        trace.append(item)
        if op == "JUMP_ABSOLUTE":
            pc = arg
        elif op == "JUMP_FORWARD":
            pc += arg
        elif op == "LOAD_CONST":
            stack.append(code.co_consts[arg])
        elif op in ("LOAD_NAME", "LOAD_GLOBAL"):
            name = code.co_names[arg]
            stack.append(values.get(name, Ref(name)))
        elif op == "STORE_NAME":
            name = code.co_names[arg]
            values[name] = stack.pop()
            if name == stop_name:
                return values, trace
        elif op == "IMPORT_NAME":
            stack.pop(); stack.pop()
            stack.append(Ref(code.co_names[arg]))
        elif op == "IMPORT_FROM":
            stack.append(Ref(code.co_names[arg]))
        elif op == "LOAD_ATTR":
            base = stack.pop()
            if not isinstance(base, Ref):
                raise ValueError("Only inert attributes allowed in declaration prefix")
            stack.append(Ref(f"{base.name}.{code.co_names[arg]}"))
        elif op == "POP_TOP":
            stack.pop()
        elif op == "UNPACK_SEQUENCE":
            value = stack.pop()
            if not isinstance(value, (tuple, list)) or len(value) != arg:
                raise ValueError("Only literal fixed-size sequences may be unpacked")
            stack.extend(reversed(value))
        elif op == "DUP_TOP":
            stack.append(stack[-1])
        elif op == "ROT_TWO":
            stack[-2:] = [stack[-1], stack[-2]]
        elif op == "ROT_THREE":
            stack[-3:] = [stack[-1], stack[-3], stack[-2]]
        elif op == "MAKE_FUNCTION":
            function_code = stack.pop()
            if not hasattr(function_code, "co_code"):
                raise ValueError("Function binding lacks static code")
            if arg:
                del stack[-arg:]
            stack.append(Ref(f"function:{function_code.co_name}"))
        elif op == "CALL_FUNCTION":
            positional, keywords = arg & 255, arg >> 8
            if keywords:
                raise ValueError("Keyword call outside declaration scope")
            args = stack[-positional:] if positional else []
            if positional:
                del stack[-positional:]
            function = stack.pop()
            if generators and isinstance(function, Ref) and function.name in ("idGenerator", "simpleIdGenerator"):
                if len(args) != 1 or type(args[0]) is not int:
                    raise ValueError("Unexpected enum-generator arguments")
                stack.append(EnumCursor(args[0]))
            elif generators and isinstance(function, Ref) and function.name == "next":
                if len(args) != 1 or not isinstance(args[0], EnumCursor):
                    raise ValueError("next() does not consume the declared enum cursor")
                cursor = args[0]
                stack.append(cursor.value)
                cursor.value += cursor.step
            else:
                stack.append(Ref(f"inert_call:{getattr(function, 'name', 'unknown')}"))
        elif op in ("BUILD_TUPLE", "BUILD_LIST", "BUILD_SET"):
            args = stack[-arg:] if arg else []
            if arg:
                del stack[-arg:]
            stack.append(tuple(args) if op == "BUILD_TUPLE" else set(args) if op == "BUILD_SET" else list(args))
        elif op in ("BINARY_AND", "BINARY_OR", "BINARY_XOR"):
            right, left = stack.pop(), stack.pop()
            if type(left) is not type(right) or type(left) not in (int, set):
                raise ValueError("Only literal integer/set bit operations are allowed")
            stack.append(left & right if op == "BINARY_AND" else left | right if op == "BINARY_OR" else left ^ right)
        elif op in ("BINARY_ADD", "INPLACE_ADD", "BINARY_SUBTRACT", "INPLACE_SUBTRACT", "BINARY_MULTIPLY", "INPLACE_MULTIPLY", "BINARY_DIVIDE", "BINARY_MODULO"):
            right, left = stack.pop(), stack.pop()
            if type(left) not in (int, float) or type(right) not in (int, float):
                raise ValueError("Only literal arithmetic is allowed")
            if op.endswith("ADD"): value = left + right
            elif op.endswith("SUBTRACT"): value = left - right
            elif op.endswith("MULTIPLY"): value = left * right
            elif op.endswith("MODULO"): value = left % right
            else: value = left // right if type(left) is int and type(right) is int else left / right
            stack.append(value)
        elif op == "COMPARE_OP":
            right, left = stack.pop(), stack.pop()
            literal_types = (int, float, bool, tuple, list, set, str, bytes, type(None))
            if type(left) not in literal_types or type(right) not in literal_types or arg not in range(8):
                raise ValueError(f"Declaration branch is not a literal comparison: {type(left).__name__}/{type(right).__name__}/{arg}")
            comparisons = {0: lambda: left < right, 1: lambda: left <= right, 2: lambda: left == right,
                           3: lambda: left != right, 4: lambda: left > right, 5: lambda: left >= right,
                           6: lambda: left in right, 7: lambda: left not in right}
            stack.append(comparisons[arg]())
        elif op in ("POP_JUMP_IF_TRUE", "POP_JUMP_IF_FALSE"):
            condition = stack.pop()
            if type(condition) not in (int, float, bool):
                raise ValueError("Non-literal branch in declaration prefix")
            taken = bool(condition) if op == "POP_JUMP_IF_TRUE" else not condition
            item["branch_taken"] = bool(taken)
            if taken:
                pc = arg
        else:
            raise ValueError(f"Unsupported declaration opcode {op} at {item['offset']}")
    raise ValueError("Declaration instruction budget exceeded")


def trace_record(member, path, code):
    return {"member": member, "code_path": path, "code_sha256": digest(as_bytes(code.co_code)),
            "parameters": list(code.co_varnames[:code.co_argcount]), "instructions": reachable_trace(code)}


def method_record(modules, label, class_name, method):
    path, code = class_method(modules[label], class_name, method)
    record = trace_record(MEMBERS[label], path, code)
    record["method"] = f"{class_name}.{method}"
    return code, record


def require_symbols(record, required):
    symbols = {x.get("symbol") for x in record["instructions"]}
    if not set(required) <= symbols:
        raise ValueError(f"Missing consumption-chain symbols in {record['method']}: {set(required) - symbols}")


def require_parameters(record, expected):
    if record["parameters"] != expected:
        raise ValueError(f"Callback parameter order changed: {record['method']}")


def require_direct_call(record, method, arguments):
    """Check the actual contiguous argument loads at a consumer call site."""
    instructions = record["instructions"]
    matches = []
    for index, item in enumerate(instructions):
        if item["opcode"] != "LOAD_ATTR" or item.get("symbol") != method:
            continue
        segment = instructions[index + 1:index + 2 + len(arguments)]
        if len(segment) != len(arguments) + 1:
            continue
        loads = [(x["opcode"], x.get("symbol")) for x in segment[:-1]]
        if loads == arguments and segment[-1]["opcode"] == "CALL_FUNCTION" and segment[-1]["argument"] == len(arguments):
            matches.append({"method_load_offset": item["offset"], "instructions": segment})
    if not matches:
        raise ValueError(f"Argument-to-consumer binding changed for {method}")
    record.setdefault("verified_direct_calls", {})[method] = matches


def require_import_alias(module, symbol, expected_module, expected_export=None):
    _, instructions = declaration_prefix(module, symbol)
    matches = []
    for index, item in enumerate(instructions):
        if item["opcode"] != "STORE_NAME" or item.get("symbol") != symbol:
            continue
        previous = instructions[index - 1]
        if expected_export is None and previous["opcode"] == "IMPORT_NAME" and previous.get("symbol") == expected_module:
            matches.append(instructions[index - 1:index + 1])
        elif expected_export is not None and previous["opcode"] == "IMPORT_FROM" and previous.get("symbol") == expected_export:
            prior_imports = [j for j in range(max(0, index - 15), index) if instructions[j]["opcode"] == "IMPORT_NAME"]
            if prior_imports and instructions[prior_imports[-1]].get("symbol") == expected_module:
                matches.append(instructions[prior_imports[-1]:index + 1])
    if len(matches) != 1:
        raise ValueError(f"Unverified module alias {symbol} -> {expected_module}")
    return matches[0]


def literal_bindings(code, names):
    trace = reachable_trace(code)
    values, evidence = {}, []
    for name in names:
        matches = [index for index, item in enumerate(trace)
                   if item["opcode"] == "STORE_NAME" and item.get("symbol") == name]
        if len(matches) != 1:
            raise ValueError(f"Ambiguous literal binding: {name}")
        index = matches[0]
        before, store = trace[index - 1], trace[index]
        if before["opcode"] != "LOAD_CONST" or before["next"] != store["offset"]:
            raise ValueError(f"Not a direct literal declaration: {name}")
        values[name] = code.co_consts[before["argument"]]
        evidence.extend([before, store])
    return values, evidence


def verify_generators(module):
    proof = {}
    for method in ("__init__", "next"):
        path, code = class_method(module, "idGenerator", method)
        record = trace_record(MEMBERS["generators"], path, code)
        record["method"] = f"idGenerator.{method}"
        proof[method] = record
    if proof["__init__"]["parameters"] != ["self", "start", "step"]:
        raise ValueError("idGenerator initializer signature changed")
    require_symbols(proof["__init__"], ["start", "step", "_idGenerator__id", "_idGenerator__step"])
    require_symbols(proof["next"], ["_idGenerator__id", "_idGenerator__step", "append"])
    next_ops = [i["opcode"] for i in proof["next"]["instructions"] if not i["opcode"].startswith("JUMP")]
    expected = ["LOAD_FAST", "LOAD_ATTR", "STORE_FAST", "LOAD_FAST", "LOAD_ATTR", "LOAD_ATTR", "LOAD_FAST", "CALL_FUNCTION", "POP_TOP", "LOAD_FAST", "DUP_TOP", "LOAD_ATTR", "LOAD_FAST", "LOAD_ATTR", "INPLACE_ADD", "ROT_TWO", "STORE_ATTR", "LOAD_FAST", "RETURN_VALUE"]
    if next_ops != expected:
        raise ValueError("Enum next() no longer returns the old value and increments once")
    # The generator function is bound by its verified positional module constant.
    candidates = [(i, c) for i, c in enumerate(module.co_consts)
                  if hasattr(c, "co_code") and c.co_varnames == ("start", "end", "step") and not c.co_names]
    if len(candidates) != 1:
        raise ValueError("Ambiguous simpleIdGenerator implementation")
    index, simple = candidates[0]
    simple_record = trace_record(MEMBERS["generators"], f"module.co_consts[{index}]", simple)
    ops = [i["opcode"] for i in simple_record["instructions"]]
    if ops.count("YIELD_VALUE") != 1 or ops.count("INPLACE_ADD") != 1:
        raise ValueError("simpleIdGenerator iteration changed")
    # Verify defaults at the actual MAKE_FUNCTION binding, not by assumption.
    def defaults_for(code, binding):
        instructions = reachable_trace(code)
        matches = [index for index, item in enumerate(instructions)
                   if item["opcode"] == "STORE_NAME" and item.get("symbol") == binding]
        if len(matches) != 1:
            raise ValueError("Ambiguous generator default binding")
        index = matches[0]
        make = instructions[index - 1]
        if make["opcode"] != "MAKE_FUNCTION":
            raise ValueError("Generator is not bound from a static function")
        count = make["argument"]
        segment = instructions[index - count - 2:index + 1]
        if any(a["next"] != b["offset"] for a, b in zip(segment, segment[1:])):
            raise ValueError("Non-contiguous generator default construction")
        defaults = []
        for item in segment[:count]:
            if item["opcode"] == "LOAD_CONST":
                defaults.append(code.co_consts[item["argument"]])
            elif item["opcode"] == "LOAD_NAME":
                defaults.append(Ref(item["symbol"]))
            else:
                raise ValueError("Generator default is not a literal or inert bound name")
        proof[f"{binding}_default_binding"] = segment
        return defaults
    _, id_class = paired_class_code(module, "idGenerator")
    id_defaults = defaults_for(id_class, "__init__")
    simple_defaults = defaults_for(module, "simpleIdGenerator")
    if id_defaults != [1] or len(simple_defaults) != 3 or simple_defaults[0] != 0 or simple_defaults[2] != 1:
        raise ValueError("Enum generator defaults changed")
    proof.update(simple=simple_record, verified_default_step=1)
    return proof


def verify_native_camera(executable: Path):
    """Bind the camera word to tarKey through native getter and packet writes."""
    from extract_units_schema import NativeImage
    image = NativeImage(executable)
    expected_hash = "48dd69c535cd733909d78f8c4d202c86d562845f6431607de3a08945c5226d6f"
    if digest(image.raw) != expected_hash:
        raise ValueError("Camera native anchors are not valid for this executable")
    checks = (
        (0x586980, "jmp", "0x140584190"),
        (0x58432F, "call", "0x140591d20"),
        (0x584338, "mov", "rcx, qword ptr [r14 + 0x260]"),
        (0x58436F, "mov", "eax, dword ptr [rsp + 0x90]"),
        (0x584376, "mov", "dword ptr [rcx + 0x164], eax"),
        (0x59FB3E, "mov", "rbx, rcx"),
        (0x59FD2D, "mov", "edx, 0x25"),
        (0x59FD35, "lea", "r9d, [rdx + 0x17]"),
        (0x59FD39, "call", "0x14057dbe0"),
        (0x57DC37, "mov", "dword ptr [rbp + 0x108], 0"),
        (0x59FD66, "add", "dword ptr [rdx + 0x108], 0x10"),
        (0x59FDA8, "add", "dword ptr [r8 + 0x108], 0xc"),
        (0x59FDDD, "add", "dword ptr [r8 + 0x108], 4"),
        (0x59FDEC, "lea", "rax, [rbx + 0x164]"),
        (0x59FE10, "mov", "eax, dword ptr [rax]"),
        (0x59FE19, "mov", "dword ptr [rdx + rcx], eax"),
        (0x59FE1C, "add", "dword ptr [r8 + 0x108], 4"),
        (0x58E54F, "mov", "eax, dword ptr [r8 + 0x164]"),
        (0x58E90E, "call", "0x140592020"),
    )
    verified = []
    for rva, mnemonic, operands in checks:
        instruction = image.instructions(rva, 16)[0]
        if (instruction.mnemonic, instruction.op_str) != (mnemonic, operands):
            raise ValueError(f"Camera native anchor changed at {rva:x}")
        verified.extend(image.serialize([instruction]))
    strings = []
    for rva, expected in ((0x585D4B, "setCameraParams"), (0x591D52, "tarKey"), (0x592072, "tarKey")):
        instruction = image.instructions(rva, 7)[0]
        target = image.rip_target(instruction, instruction.operands[1])
        if image.cstring(target) != expected:
            raise ValueError("Camera method/field string binding changed")
        strings.append({"instruction_rva": hex(rva), "string_rva": hex(target), "value": expected})
    ranges = {}
    for label, start, end in (("setter", 0x58431F, 0x58437C), ("tarKey_lookup", 0x591D20, 0x591E32),
                              ("packet_header", 0x57DBE0, 0x57DC47), ("packet_writer", 0x59FD2D, 0x59FEB8),
                              ("getter_source", 0x58E538, 0x58E56D), ("getter_export", 0x58E8DB, 0x58E913)):
        instructions = image.instructions(start, end - start)
        if sum(i.size for i in instructions) != end - start:
            raise ValueError("Incomplete native evidence disassembly")
        ranges[label] = {"start_rva": hex(start), "end_rva": hex(end),
                         "sha256": digest(image.pe.get_data(start, end - start)), "instructions": image.serialize(instructions)}
    return {"executable": str(executable.resolve()), "executable_sha256": expected_hash,
            "version_info": image.version_info, "packet_type": 0x25, "payload_length": 60,
            "wire_field_offset": 32, "wire_field_size": 4, "native_object_offset": "0x164",
            "python_attribute": "tarKey", "write_prefix_lengths": [16, 12, 4],
            "anchors": verified, "strings": strings, "ranges": ranges,
            "remaining_unknown": "Mode-specific key-state encoding is not mapped; original classification remains opaque"}


def extract(scripts_zip: Path, manifest_path: Path):
    manifest = json.loads(manifest_path.read_text("utf-8"))
    archive_hash = digest(scripts_zip.read_bytes())
    if manifest["build"] != "13357625" or archive_hash != manifest["scripts_zip_audit"]["sha256"]:
        raise ValueError("Client archive is not the pinned 15.9 source")
    modules, sources = {}, []
    with ZipFile(scripts_zip) as archive:
        for label, member in MEMBERS.items():
            raw = archive.read(member)
            code, diagnostic = decrypt_pyc(raw)
            modules[label] = code
            sources.append({"member": member, "raw_sha256": digest(raw), "marshal_sha256": diagnostic["marshal_sha256"]})
    generator_proof = verify_generators(modules["generators"])
    camera_path, camera_class = paired_class_code(modules["camera"], "CameraMode")
    camera_values, camera_trace = declaration_prefix(camera_class, "DockTrajectoryEditor", generators=True)
    weapon_path, weapon_class = paired_class_code(modules["weapon"], "WeaponType")
    weapon_values, weapon_trace = declaration_prefix(weapon_class, "SQUADRON", generators=True)
    lock_path, lock_class = paired_class_code(modules["locks"], "WeaponLocks")
    lock_values, lock_trace = declaration_prefix(lock_class, "LOCK_TARGET")
    cruise_values, cruise_trace = literal_bindings(modules["replay"], ["MSG_SPEED_EVENTS_REPLAY", "MSG_ANGLE_EVENTS_REPLAY", "MSG_DEEP_EVENTS_REPLAY"])
    movement_values, movement_trace = declaration_prefix(modules["movement"], "ANGLE_CONTROL_STATES")
    enum_map = lambda values: {str(v): k for k, v in values.items() if type(v) is int and not k.startswith("__")}
    camera_map, weapon_map = enum_map(camera_values), enum_map(weapon_values)
    lock_map = {str(v): k for k, v in lock_values.items() if k.startswith("LOCK_")}
    axis_map = {str(cruise_values[k]): name for k, name in (
        ("MSG_SPEED_EVENTS_REPLAY", "speedCruise"), ("MSG_ANGLE_EVENTS_REPLAY", "angleCruise"),
        ("MSG_DEEP_EVENTS_REPLAY", "deepAngleCruise"))}
    if len(camera_map) != 22 or len(weapon_map) != 17 or lock_map != {"0": "LOCK_NONE", "1": "LOCK_ABSOLUTE", "2": "LOCK_RELATIVE", "3": "LOCK_TARGET"}:
        raise ValueError("Unexpected target-client enumeration dimensions")
    proofs = {}
    proofs["module_aliases"] = {
        "replay_Camera": require_import_alias(modules["replay"], "Camera", "ma02187ae"),
        "camera_generator": require_import_alias(modules["camera"], "simpleIdGenerator", "ConstantsUtils", "simpleIdGenerator"),
        "weapon_generator": require_import_alias(modules["weapon"], "idGenerator", "ConstantsUtils", "idGenerator"),
    }
    targeting_aliases, targeting_alias_trace = declaration_prefix(modules["targeting"], "LOCK_TARGET")
    for label in ("LOCK_NONE", "LOCK_ABSOLUTE", "LOCK_RELATIVE", "LOCK_TARGET"):
        if targeting_aliases[label] != Ref(f"WeaponLocks.{label}"):
            raise ValueError("Targeting lock constants no longer bind to WeaponLocks")
    client_locks_path, client_locks = paired_class_code(modules["client_components"], "WeaponLocks")
    if client_locks.co_names != ("__name__", "__module__", "getTargetPlane"):
        raise ValueError("Client WeaponLocks subclass now overrides additional members")
    client_trace = reachable_trace(modules["client_components"])
    base_stores = [i for i, x in enumerate(client_trace) if x["opcode"] == "STORE_NAME" and x.get("symbol") == "WeaponLocksBase"]
    class_stores = [i for i, x in enumerate(client_trace) if x["opcode"] == "STORE_NAME" and x.get("symbol") == "WeaponLocks"]
    if len(base_stores) != 1 or len(class_stores) != 1:
        raise ValueError("Ambiguous client WeaponLocks base declaration")
    base_segment = client_trace[base_stores[0] - 4:base_stores[0] + 1]
    class_segment = client_trace[class_stores[0] - 7:class_stores[0] + 1]
    if not any(x["opcode"] == "IMPORT_NAME" and x.get("symbol") == "Components" for x in base_segment):
        raise ValueError("Client WeaponLocks does not inherit Components.WeaponLocks")
    if not any(x["opcode"] == "LOAD_NAME" and x.get("symbol") == "WeaponLocksBase" for x in class_segment):
        raise ValueError("Client WeaponLocks class uses a different base")
    proofs["lock_type_binding"] = {"targeting_aliases": targeting_alias_trace,
                                   "client_base_import": base_segment, "client_class_binding": class_segment,
                                   "client_class_path": client_locks_path, "class_own_names": list(client_locks.co_names)}
    requirements = {
        "camera_callback": ("replay", "BattleReplay", "onChangeCameraMode", ["self", "mode"], ["mode", "setModeDirect", "_BattleReplay__lastCameraMode", "onChangeCameraMode"]),
        "camera_enum_consumer": ("replay", "BattleReplay", "setCameraControl", ["self", "flag"], ["_BattleReplay__lastCameraMode", "Camera", "CameraMode", "ShellTracker"]),
        "weapon_callback": ("replay", "BattleReplay", "onSetWeaponLock", ["self", "weaponType", "lockType", "targetId"], ["commandLock", "onSetWeaponLock"]),
        "weapon_consumer": ("targeting", "ClientTargeting", "setWeaponLock", ["self", "weaponType", "lockType", "targetId", "syncCell"], ["LOCK_TARGET", "_ClientTargeting__weaponLocks", "setLock", "getLockValues"]),
        "weapon_command": ("targeting", "ClientTargeting", "commandLock", ["self", "weaponType", "lockType", "targetId"], ["setWeaponLock", "onSetWeaponLock", "isLockPossible"]),
        "cruise_consumer": ("replay", "BattleReplay", "onChangeCruiseState", ["self", "cruiseType", "state"], ["MSG_SPEED_EVENTS_REPLAY", "MSG_ANGLE_EVENTS_REPLAY", "MSG_DEEP_EVENTS_REPLAY", "speedCruise", "angleCruise", "deepAngleCruise", "setCruiseState"]),
        "tracking_callback": ("replay", "BattleReplay", "onChangeShotTracking", ["self", "ownerId", "shotId"], ["onChangeShotTracking", "tryGetShot", "setTrackingTarget"]),
        "movement_bindings": ("movement", "MovementControl", "__init__", None, ["CruiseControlledValue", "CRUISE_CONTROL_STATES", "ANGLE_CONTROL_STATES", "speedCruise", "angleCruise"]),
        "movement_state_lookup": ("movement", "CruiseControlledValue", "setCruiseState", ["self", "state", "sendFlag"], ["states", "state", "targetValue"]),
    }
    for key, (label, cls, method, parameters, symbols) in requirements.items():
        code, record = method_record(modules, label, cls, method)
        require_symbols(record, symbols)
        if parameters is not None:
            require_parameters(record, parameters)
        proofs[key] = record
    require_direct_call(proofs["camera_callback"], "setModeDirect", [("LOAD_FAST", "mode")])
    require_direct_call(proofs["weapon_callback"], "commandLock", [("LOAD_FAST", name) for name in ("weaponType", "lockType", "targetId")])
    require_direct_call(proofs["weapon_callback"], "onSetWeaponLock", [("LOAD_FAST", name) for name in ("weaponType", "lockType", "targetId")])
    require_direct_call(proofs["tracking_callback"], "onChangeShotTracking", [("LOAD_FAST", "ownerId"), ("LOAD_FAST", "shotId")])
    for name, constant in (("Speed", "MSG_SPEED_EVENTS_REPLAY"), ("Angle", "MSG_ANGLE_EVENTS_REPLAY"), ("Deep", "MSG_DEEP_EVENTS_REPLAY")):
        _, record = method_record(modules, "replay", "BattleReplay", f"_BattleReplay__onCruise{name}Changed")
        require_symbols(record, [constant, "onChangeCruiseState", "state"])
        require_direct_call(record, "onChangeCruiseState", [("LOAD_GLOBAL", constant), ("LOAD_FAST", "state")])
        proofs[f"cruise_{name.lower()}_recorder"] = record
    # Verify the mapping helper's formula before representing its literal result.
    make_candidates = [(i, c) for i, c in enumerate(modules["movement"].co_consts)
                       if hasattr(c, "co_code") and c.co_names == ("index", "dict", "range", "len")]
    if len(make_candidates) != 1:
        raise ValueError("Movement-state dictionary helper is ambiguous")
    make_index, make_code = make_candidates[0]
    make_proof = trace_record(MEMBERS["movement"], f"module.co_consts[{make_index}]", make_code)
    make_ops = [i["opcode"] for i in make_proof["instructions"]]
    if make_ops.count("BINARY_SUBTRACT") != 1 or make_ops.count("BINARY_SUBSCR") != 1 or make_ops.count("LIST_APPEND") != 1:
        raise ValueError("Movement states no longer index around the zero entry")
    def make_states(parts):
        if not isinstance(parts, (tuple, list)) or not all(type(x) in (int, float) for x in parts) or parts.count(0.0) != 1:
            raise ValueError("Movement parts must contain exactly one neutral zero")
        zero = parts.index(0.0)
        return {str(i - zero): value for i, value in enumerate(parts)}
    speed_states = make_states(movement_values["CRUISE_CONTROL_PARTS"])
    angle_states = make_states(movement_values["ANGLE_CONTROL_PARTS"])
    # Static evidence for the camera auxiliary word is retained without binding a wire offset.
    camera_auxiliary = {}
    for method in ("_BattleReplay__replayRecordingCameraUpdate", "_BattleReplay__replayPlayingCameraUpdate"):
        _, record = method_record(modules, "replay", "BattleReplay", method)
        camera_auxiliary[method] = record
    native_camera = verify_native_camera(scripts_zip.parent.parent / "bin64" / "WorldOfWarships64.exe")
    result = {
        "schema_version": 1, "client_version": VERSION, "status": "partial",
        "source_archive": str(scripts_zip.resolve()), "source_archive_sha256": archive_hash,
        "sources": sources, "wire_layout_source": UPSTREAM_URL,
        "mappings": {"camera_mode": camera_map, "weapon_type": weapon_map, "weapon_lock_type": lock_map,
                     "cruise_axis": axis_map, "cruise_speed_state": speed_states, "cruise_angle_state": angle_states},
        "declarations": {
            "camera": {"member": MEMBERS["camera"], "class_path": camera_path, "instructions": camera_trace},
            "weapon": {"member": MEMBERS["weapon"], "class_path": weapon_path, "instructions": weapon_trace},
            "locks": {"member": MEMBERS["locks"], "class_path": lock_path, "instructions": lock_trace},
            "cruise": {"member": MEMBERS["replay"], "instructions": cruise_trace},
            "movement": {"member": MEMBERS["movement"], "instructions": movement_trace,
                         "make_states_formula": "ordinal minus index of zero maps to the literal control part",
                         "helper": make_proof},
            "generator_semantics": generator_proof},
        "consumption_chains": proofs,
        "native_camera_word": native_camera,
        "tracking_semantics": {"owner_field": "entity_id", "shot_id_field": "tracking_value_raw",
                               "lookup": "shotsManager.tryGetShot((ownerId, shotId))",
                               "consumer": "Camera.get().setTrackingTarget(found_shot)",
                               "not_firing_or_hit_event": True},
        "unresolved": {"camera_auxiliary_word": {"status": "wire_binding_verified_encoding_unresolved",
                       "finding": "payload offset 32 is CameraFrameParams.tarKey; the mode-specific key encoding remains raw",
                       "traces": camera_auxiliary},
                       "cruise_depth_state": "dynamic submarine states; no depth-key samples in current target corpus",
                       "terminal_0xffffffff": "No new recorder/checksum evidence; no repeated hash guessing performed"},
        "limitations": ["Annotations preserve wire fields and original classifications.",
                        "Control fractions are requested states, not measured speed, rudder angle or travel.",
                        "Tracking identifiers do not prove a newly fired shot or a hit.",
                        "Unknown enum values remain raw and are diagnosed without throwing."]}
    return result


def audit_samples(profile, matrix_path):
    from wows_training.packet_semantics import annotate_packet
    matrix_bytes = matrix_path.read_bytes()
    matrix = json.loads(matrix_bytes)
    counts, values, statuses = Counter(), defaultdict(Counter), Counter()
    examples, failure_groups = {}, {}
    files, tracking_owner_matches, tracking_participant_matches, tracking_total = 0, 0, 0, 0
    for sample in matrix["results"]:
        path = Path(sample["replay"])
        raw = path.read_bytes()
        if digest(raw) != sample["sha256"]:
            raise ValueError("Sample SHA256 changed since the validation matrix")
        replay = read_replay(path)
        version = replay.engine_data["clientVersionFromExe"]
        if version.replace(",", ".") != VERSION:
            continue
        files += 1
        detail = json.loads(Path(sample["report"]).read_text("utf-8"))
        if detail.get("sha256") != sample["sha256"]:
            raise ValueError("Referenced probe uses a different replay")
        host = next((p for p in detail.get("roster", []) if p["name"] == replay.engine_data.get("playerName")), {})
        participant_ids = {p.get("shipId") for p in detail.get("roster", [])}
        for frame in packet_frames(replay.decrypted_data):
            if frame.type not in (0x25, 0x27, 0x30, 0x32, 0x33):
                continue
            decoded = decode_packet(frame.type, frame.payload, version)
            annotated = annotate_packet(decoded, profile, replay_version=version)
            semantics = annotated["semantics"]
            key = f"0x{frame.type:02x}"
            counts[key] += 1
            statuses[semantics["status"]] += 1
            if semantics["status"] != "verified":
                group_key = key + ":" + "|".join(semantics["diagnostic"])
                group = failure_groups.setdefault(group_key, {"kind": key, "count": 0, "diagnostic": semantics["diagnostic"],
                                                               "first_example": {"sha256": sample["sha256"], "offset": frame.offset}})
                group["count"] += 1
            fields = decoded["fields"]
            if frame.type == 0x25: value = str(fields.get("auxiliary_word_raw_u32"))
            elif frame.type == 0x27: value = str(fields.get("mode_raw"))
            elif frame.type == 0x30: value = f"{fields.get('weapon_type_raw')},{fields.get('lock_type_raw')}"
            elif frame.type == 0x32: value = f"{fields.get('key_raw')},{fields.get('value_raw')}"
            else:
                value = "owner_and_shot_identifier"
                tracking_total += 1
                tracking_owner_matches += fields.get("entity_id") == host.get("shipId")
                tracking_participant_matches += fields.get("entity_id") in participant_ids
            values[key][value] += 1
            example_key = f"{key}:{value}"
            if example_key not in examples:
                examples[example_key] = {"replay_sha256": sample["sha256"], "packet_offset": frame.offset,
                                         "packet_clock": frame.clock, "payload_sha256": decoded["payload_sha256"],
                                         "payload_length": len(frame.payload), "annotation": annotated}
    return {"matrix_sha256": digest(matrix_bytes), "target_files": files, "packet_counts": dict(counts),
            "annotation_status_counts": dict(statuses), "raw_value_counts": {k: dict(v) for k, v in values.items()},
            "tracking_owner_matches": tracking_owner_matches, "tracking_packets": tracking_total,
            "tracking_owner_is_participant": tracking_participant_matches,
            "unresolved_occurrence_groups": list(failure_groups.values()), "examples": examples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts-zip", type=Path, required=True)
    parser.add_argument("--resource-manifest", type=Path, default=ROOT / "artifacts/p0/resource_manifest.json")
    parser.add_argument("--matrix", type=Path, default=ROOT / "artifacts/p0/validation_matrix.json")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/p0/packet_semantics.json")
    parser.add_argument("--static-only", action="store_true", help="Extract stable definitions without needing replay reports.")
    parser.add_argument("--audit-output", type=Path, default=ROOT / "artifacts/p0/packet_semantics_audit.json")
    args = parser.parse_args()
    profile = extract(args.scripts_zip, args.resource_manifest)
    profile["extractor_sha256"] = digest(Path(__file__).read_bytes())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(profile, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    summary = {"output": str(args.output), "mappings": profile["mappings"]}
    if not args.static_only:
        sample_audit = audit_samples(profile, args.matrix)
        sample_audit["profile_sha256"] = digest(args.output.read_bytes())
        sample_audit["source_archive_sha256"] = profile["source_archive_sha256"]
        args.audit_output.parent.mkdir(parents=True, exist_ok=True)
        args.audit_output.write_text(json.dumps(sample_audit, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        summary["sample_validation"] = {k: v for k, v in sample_audit.items() if k not in ("examples", "unresolved_occurrence_groups", "raw_value_counts")}
    print(json.dumps(summary, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()

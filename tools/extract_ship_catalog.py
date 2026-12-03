"""Build a minimal ship ID catalogue using two explicit inert pickle classes."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import pickle
import pickletools
import struct
import zlib


ALLOWED_GLOBALS = frozenset({("GameParams", "GPData"), ("GameParams", "TypeInfo")})
MAX_DECOMPRESSED_BYTES = 512 * 1024 * 1024


class PassiveRecord:
    """Store data only; never import or execute a class from the game client."""
    def __init__(self, *args):
        self._constructor_args = args

    def __setstate__(self, state):
        if isinstance(state, dict):
            self.__dict__.update(state)
        elif isinstance(state, tuple) and len(state) == 2 and isinstance(state[1], dict):
            if state[0] is not None and not isinstance(state[0], dict):
                raise pickle.UnpicklingError("Unsupported object state")
            if state[0]:
                self.__dict__.update(state[0])
            self.__dict__.update(state[1])
        else:
            raise pickle.UnpicklingError("Unsupported object state")


class GPDataRecord(PassiveRecord):
    pass


class TypeInfoRecord(PassiveRecord):
    pass


class RestrictedGameParamsUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        allowed = {("GameParams", "GPData"): GPDataRecord, ("GameParams", "TypeInfo"): TypeInfoRecord}
        try:
            return allowed[(module, name)]
        except KeyError:
            raise pickle.UnpicklingError(f"Blocked pickle global: {module}.{name}") from None

    def persistent_load(self, persistent_id):
        raise pickle.UnpicklingError("Persistent pickle IDs are disabled")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect_pickle(data: bytes) -> dict:
    globals_seen = set()
    counts = Counter()
    last_opcode = None
    last_position = -1
    for opcode, argument, position in pickletools.genops(data):
        counts[opcode.name] += 1
        last_opcode, last_position = opcode.name, position
        if opcode.name in {"EXT1", "EXT2", "EXT4", "PERSID", "BINPERSID", "STACK_GLOBAL"}:
            raise pickle.UnpicklingError(f"Disabled pickle opcode: {opcode.name}")
        if opcode.name in {"GLOBAL", "INST"}:
            parts = tuple(str(argument).split(" ", 1))
            if parts not in ALLOWED_GLOBALS:
                raise pickle.UnpicklingError(f"Unapproved pickle global: {argument}")
            globals_seen.add(parts)
    if last_opcode != "STOP" or last_position != len(data) - 1:
        raise pickle.UnpicklingError("Expected one complete pickle stream without trailing objects")
    return {"globals": [".".join(pair) for pair in sorted(globals_seen)], "opcodes": sum(counts.values()), "scan_complete": True}


def load_gameparams(payload: bytes) -> tuple[dict, dict]:
    decoder = zlib.decompressobj()
    decoded = decoder.decompress(payload[::-1], MAX_DECOMPRESSED_BYTES + 1)
    if len(decoded) > MAX_DECOMPRESSED_BYTES or decoder.unconsumed_tail or not decoder.eof:
        raise ValueError("Invalid or oversized GameParams compressed stream")
    diagnostic = inspect_pickle(decoded)
    root = RestrictedGameParamsUnpickler(io.BytesIO(decoded), encoding="latin1").load()
    if not isinstance(root, dict) or not isinstance(root.get(""), dict):
        raise ValueError("Expected GameParams dictionary with an explicit global region")
    diagnostic.update({
        "source_sha256": digest(payload), "decoded_sha256": digest(decoded),
        "decoded_size_bytes": len(decoded), "zlib_trailing_bytes_hex": decoder.unused_data.hex(),
        "trailing_bytes_interpretation": "preserved source wrapper bytes; not interpreted",
        "allowed_globals": [".".join(pair) for pair in sorted(ALLOWED_GLOBALS)],
        "client_code_executed": False, "region_keys": list(root),
    })
    return root, diagnostic


def fields(value) -> dict:
    if isinstance(value, PassiveRecord):
        return vars(value)
    return value if isinstance(value, dict) else {}


def minimal_catalog(root: dict) -> dict:
    params = root[""]
    ships = {}
    for key, raw in params.items():
        value = fields(raw)
        typeinfo = fields(value.get("typeinfo"))
        if typeinfo.get("type") != "Ship":
            continue
        ship_id = value.get("id")
        if not isinstance(ship_id, int) or isinstance(ship_id, bool):
            raise ValueError(f"Ship has no numeric ID: {key}")
        modules = []
        for module_name, module in fields(value.get("ShipUpgradeInfo")).items():
            module_data = fields(module)
            if not module_data.get("ucType"):
                continue
            modules.append({
                "internal_name": module_name, "id": fields(params.get(module_name)).get("id"),
                "component_type": module_data["ucType"],
            })
        abilities = []
        for slot_name, slot in fields(value.get("ShipAbilities")).items():
            slot_data = fields(slot)
            for entry in slot_data.get("abils", []):
                if not isinstance(entry, (list, tuple)) or len(entry) != 2 or not all(isinstance(v, str) for v in entry):
                    raise ValueError(f"Unexpected ability reference in {key}/{slot_name}")
                ability_name, variant = entry
                abilities.append({
                    "slot_name": slot_name, "slot": slot_data.get("slot"),
                    "internal_name": ability_name, "variant": variant,
                    "id": fields(params.get(ability_name)).get("id"),
                })
        record = {
            "ship_id": ship_id, "internal_name": str(value.get("name") or key),
            "parameter_key": str(key), "index": value.get("index"),
            "species": typeinfo.get("species"), "tier": value.get("level"),
            "nation": typeinfo.get("nation"),
            "modules": sorted(modules, key=lambda item: item["internal_name"]),
            "abilities": sorted(abilities, key=lambda item: (item["slot_name"], item["internal_name"], item["variant"])),
        }
        if str(ship_id) in ships and ships[str(ship_id)] != record:
            raise ValueError(f"Conflicting ship ID: {ship_id}")
        ships[str(ship_id)] = record
    if not ships:
        raise ValueError("No ship records found in global GameParams region")
    return dict(sorted(ships.items(), key=lambda item: int(item[0])))


def _inventory_replay_inputs(replay_dir: Path, build: str, inventory: Path | None = None,
                             accepted: list[dict] | None = None) -> tuple[list, dict]:
    if inventory is not None and accepted is not None:
        raise ValueError("Pass either inventory or accepted records, not both")
    selection = {"mode": "directory_scan", "excluded_sources": [], "excluded_inventory_diagnostics": []}
    if inventory is None and accepted is None:
        return [(path, None) for path in sorted(replay_dir.glob("*.wowsreplay"))], selection
    if inventory is not None:
        inventory_bytes = Path(inventory).read_bytes()
        report = json.loads(inventory_bytes)
        if report.get("schema_version") != 1 or report.get("scope") != "read_only_replay_header_inventory":
            raise ValueError("Unsupported replay inventory schema")
        accepted = report.get("replays")
        selection.update({"mode": "verified_inventory_local_files", "inventory_path": str(Path(inventory).resolve()),
                          "inventory_sha256": digest(inventory_bytes),
                          "excluded_inventory_diagnostics": report.get("diagnostics", [])})
    else:
        selection["mode"] = "accepted_inventory_records"
    if not isinstance(accepted, list):
        raise ValueError("Inventory accepted replay records must be a list")
    chosen = []
    selected_paths, selected_hashes = {}, set()
    root = replay_dir.resolve()
    for record in accepted:
        if not isinstance(record, dict):
            raise ValueError("Invalid accepted replay record")
        header = record.get("raw_header", {})
        version = str(header.get("clientVersionFromExe", "")) if isinstance(header, dict) else ""
        parts = [part.strip() for part in version.replace(".", ",").split(",")]
        sources = record.get("sources", [])
        if not isinstance(sources, list):
            raise ValueError("Inventory sources must be a list")
        if record.get("validation") != "header_only_body_not_decoded":
            reason = "inventory_header_not_validated"
        elif len(parts) != 4 or not all(part.isdigit() for part in parts) or parts[-1] != build:
            reason = "different_or_unverified_client_build"
        else:
            reason = None
        for source in sorted(sources, key=lambda item: str(item.get("path", item.get("display_path", "")))):
            label = source.get("display_path") or source.get("path") or str(source)
            if reason is not None or source.get("kind") != "file":
                selection["excluded_sources"].append({"source": label, "reason": reason or "zip_or_non_file_source_not_in_local_coverage"})
                continue
            path = Path(source["path"]).resolve()
            if not path.is_relative_to(root):
                selection["excluded_sources"].append({"source": str(path), "reason": "outside_requested_replay_directory"})
                continue
            expected_hash = record.get("sha256")
            size = record.get("size_bytes")
            if not isinstance(expected_hash, str) or len(expected_hash) != 64 or any(c not in "0123456789abcdef" for c in expected_hash):
                raise ValueError(f"Inventory lacks a valid SHA256 for {path}")
            if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= 512 * 1024 * 1024:
                raise ValueError(f"Inventory lacks a bounded file size for {path}")
            canonical = os.path.normcase(str(path))
            if canonical in selected_paths and selected_paths[canonical] != expected_hash:
                raise ValueError(f"Conflicting inventory hashes for the same file: {path}")
            if canonical in selected_paths or expected_hash in selected_hashes:
                selection["excluded_sources"].append({"source": str(path), "reason": "duplicate_file_or_content", "sha256": expected_hash})
                continue
            selected_paths[canonical] = expected_hash
            selected_hashes.add(expected_hash)
            chosen.append((path, {"sha256": expected_hash, "size_bytes": size, "client_version": version}))
    for path in sorted(replay_dir.rglob("*.wowsreplay")):
        if os.path.normcase(str(path.resolve())) not in selected_paths:
            label = str(path.resolve())
            if not any(item["source"] == label for item in selection["excluded_sources"]):
                selection["excluded_sources"].append({"source": label, "reason": "not_in_accepted_inventory_local_inputs"})
    selection["selected_unique_files"] = len(chosen)
    selection["scope_note"] = "Excluded inputs are not validated by this coverage check; inventory diagnostics remain reported."
    return chosen, selection


def _coverage_header(path: Path, expected: dict | None) -> tuple[dict, bytes]:
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if expected is not None and before.st_size != expected["size_bytes"]:
            raise ValueError("Selected replay size differs from inventory; file may be active or changed")
        prefix = stream.read(12)
        if len(prefix) != 12 or prefix[:4] != bytes.fromhex("12323411"):
            raise ValueError("Invalid replay header")
        blocks, length = struct.unpack("<II", prefix[4:])
        if not 1 <= blocks <= 16 or not 0 < length <= 8 * 1024 * 1024:
            raise ValueError("Invalid replay metadata length")
        header = stream.read(length)
        if len(header) != length:
            raise ValueError("Truncated replay metadata")
        metadata = json.loads(header)
        if expected is not None:
            hasher = hashlib.sha256(prefix + header)
            total = len(prefix) + len(header)
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > expected["size_bytes"]:
                    raise ValueError("Selected replay grew while verifying inventory SHA256")
                hasher.update(chunk)
            after = os.fstat(stream.fileno())
            if total != expected["size_bytes"] or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError("Selected replay changed during inventory verification")
            if hasher.hexdigest() != expected["sha256"]:
                raise ValueError("Selected replay SHA256 differs from inventory; file changed")
    return metadata, header


def replay_ship_coverage(replay_dir: Path, build: str, ships: dict, inventory: Path | None = None,
                         accepted: list[dict] | None = None) -> dict:
    records = []
    errors = []
    seen = set()
    missing = set()
    occurrences = 0
    inputs, selection = _inventory_replay_inputs(replay_dir, build, inventory, accepted)
    for path, expected in inputs:
        try:
            metadata, header = _coverage_header(path, expected)
            version = str(metadata.get("clientVersionFromExe", ""))
            if version.replace(".", ",").split(",")[-1].strip() != build:
                if expected is not None:
                    raise ValueError("Selected replay header no longer matches the inventory target build")
                continue
            ids = []
            for vehicle in metadata.get("vehicles", []):
                ship_id = vehicle.get("shipId")
                if not isinstance(ship_id, int) or isinstance(ship_id, bool):
                    raise ValueError("Replay vehicle is missing a numeric shipId")
                ids.append(ship_id)
            if not ids:
                raise ValueError("Matching replay contains no vehicle ship IDs")
            unresolved = sorted({ship_id for ship_id in ids if str(ship_id) not in ships})
            seen.update(ids)
            missing.update(unresolved)
            occurrences += len(ids)
            records.append({
                "path": str(path.resolve()), "metadata_sha256": digest(header),
                "client_version": version, "vehicle_count": len(ids),
                "ship_ids": sorted(set(ids)), "unresolved_ship_ids": unresolved,
                **({"verified_file_sha256": expected["sha256"]} if expected is not None else {}),
            })
        except (OSError, ValueError, TypeError, AttributeError, struct.error) as error:
            errors.append({"path": str(path), "error": f"{type(error).__name__}: {error}"})
    return {
        "scope": "vehicle shipId fields in metadata of local replays matching the exact client build",
        "matching_replays": len(records), "vehicle_occurrences": occurrences,
        "unique_ship_ids": len(seen), "resolved_unique_ship_ids": len(seen - missing),
        "unresolved_ship_ids": sorted(missing), "errors": errors,
        "input_selection": selection,
        "all_observed_ids_resolved": bool(records) and not missing and not errors, "replays": records,
    }


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(gameparams: Path, manifest_path: Path, build: str, replay_dir: Path, output: Path,
        inventory: Path | None = None) -> dict:
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("build") != build:
        raise ValueError("Resource manifest build does not match --build")
    if output.resolve().is_relative_to(Path(manifest["game_root"]).resolve()):
        raise ValueError("Output must be outside the game installation")
    payload = gameparams.read_bytes()
    source_entries = [record for record in manifest["resources"] if record["category"] == "game_params_raw" and Path(record["output_path"]).resolve() == gameparams.resolve()]
    if len(source_entries) != 1 or source_entries[0]["sha256"] != digest(payload):
        raise ValueError("GameParams source is not uniquely verified by the resource manifest")
    root, diagnostic = load_gameparams(payload)
    ships = minimal_catalog(root)
    coverage = replay_ship_coverage(replay_dir, build, ships, inventory=inventory)
    catalogue = {
        "catalog_version": 1, "build": build, "region_scope": "global",
        "purpose": "P0 ship ID semantic validation; not a complete gameplay parameter database",
        "source": {"path": str(gameparams.resolve()), "sha256": digest(payload), "resource_manifest": str(manifest_path.resolve()), "resource_manifest_sha256": digest(manifest_bytes)},
        "ship_count": len(ships), "ships": ships,
    }
    write_json(output, catalogue)
    diagnostic.update({
        "build": build, "catalog_path": str(output.resolve()),
        "catalog_sha256": digest(output.read_bytes()), "ship_count": len(ships),
        "species_counts": dict(Counter(item["species"] for item in ships.values())),
        "coverage": coverage, "status": "complete" if coverage["all_observed_ids_resolved"] else "partial",
        "limitations": ["Global-region definitions only; regional gameplay overrides are not applied.", "Module and ability references identify available definitions, not the configuration used in a replay.", "Only replay metadata ship IDs are checked; packet-level ID semantics remain a separate parser validation."],
    })
    diagnostic_path = output.with_name(output.stem + "_diagnostic.json")
    write_json(diagnostic_path, diagnostic)
    return diagnostic


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gameparams", type=Path, required=True)
    parser.add_argument("--resource-manifest", type=Path, required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--replay-dir", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, help="Cover only accepted local target-build files, verifying their complete SHA256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.gameparams, args.resource_manifest, args.build, args.replay_dir, args.output, args.inventory)
    except (OSError, ValueError, pickle.UnpicklingError, zlib.error) as error:
        print(json.dumps({"status": "failed", "error": f"{type(error).__name__}: {error}"}))
        return 1
    coverage = result["coverage"]
    print(json.dumps({"status": result["status"], "ships": result["ship_count"], "replays": coverage["matching_replays"], "unique_ship_ids": coverage["unique_ship_ids"], "unresolved": coverage["unresolved_ship_ids"], "errors": coverage["errors"]}, ensure_ascii=False))
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())

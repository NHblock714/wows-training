"""Extract version-pinned P0 resource evidence without executing game code."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import pickletools
import struct
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile
import zlib


MAX_RESOURCE_BYTES = 256 * 1024 * 1024
MAX_GAMEPARAMS_BYTES = 512 * 1024 * 1024
PREFERRED_MAPS = (
    "58_RidgeNew", "51_Greece", "54_Faroe", "28_naval_mission",
    "44_Path_warrior", "45_Zigzag", "35_NE_north_winter",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_child(root: Path, relative: str) -> Path:
    clean = PurePosixPath(relative.replace("\\", "/"))
    if clean.is_absolute() or not clean.parts or any(p in ("..", "") or ":" in p for p in clean.parts):
        raise ValueError(f"Unsafe resource path: {relative!r}")
    resolved = (root / Path(*clean.parts)).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"Resource escapes output directory: {relative!r}")
    return resolved


def load_idx_type():
    source = Path(__file__).resolve().parents[2] / "wows_analyzer/replay/pkg_unpacker.py"
    spec = importlib.util.spec_from_file_location("_training_legacy_idx", source)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load legacy IDX reader: {source}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module.IdxFile, source


def decompress_limited(raw: bytes, expected_limit: int, wbits: int) -> bytes:
    decoder = zlib.decompressobj(wbits)
    result = decoder.decompress(raw, expected_limit + 1)
    if len(result) > expected_limit or decoder.unconsumed_tail:
        raise ValueError("Decompressed data exceeds its size limit")
    if not decoder.eof or decoder.unused_data:
        raise ValueError("Incomplete compressed stream or unexpected trailing bytes")
    return result


def read_pkg_range(pkg_path: Path, info) -> tuple[bytes, dict]:
    """Read only the indexed byte range, validating length, output size and CRC."""
    if info.offset < 0 or info.size < 0 or info.unpacked_size < 0:
        raise ValueError("Negative package range or resource size")
    if max(info.size, info.unpacked_size) > MAX_RESOURCE_BYTES:
        raise ValueError("Resource exceeds extraction size limit")
    package_size = pkg_path.stat().st_size
    if info.offset + info.size > package_size:
        raise ValueError("Indexed byte range extends beyond package")
    with pkg_path.open("rb") as stream:
        stream.seek(info.offset)
        raw = stream.read(info.size)
    if len(raw) != info.size:
        raise ValueError("Short read from package")
    payload = decompress_limited(raw, info.unpacked_size, -zlib.MAX_WBITS) if info.compression_info else raw
    if len(payload) != info.unpacked_size:
        raise ValueError(f"Unpacked length mismatch: {len(payload)} != {info.unpacked_size}")
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    if crc != info.crc32:
        raise ValueError(f"Resource CRC mismatch: {crc:08x} != {info.crc32:08x}")
    return payload, {
        "pkg_path": str(pkg_path.resolve()), "pkg_size_bytes": package_size,
        "offset": info.offset, "stored_size_bytes": info.size,
        "stored_range_sha256": sha256(raw), "unpacked_size_bytes": len(payload),
        "crc32": f"{crc:08x}", "crc_verified": True,
        "compression_info": info.compression_info,
        "pkg_full_sha256": None,
        "hash_scope": "indexed stored range and extracted payload; not the full package",
    }


class PinnedResources:
    def __init__(self, game_root: Path, build: str):
        if not build.isdigit():
            raise ValueError("--build must be an explicit numeric build ID")
        self.game_root = game_root.resolve()
        self.build_root = self.game_root / "bin" / build
        self.idx_root = self.build_root / "idx"
        self.pkg_root = self.game_root / "res_packages"
        if not self.idx_root.is_dir() or not self.pkg_root.is_dir():
            raise FileNotFoundError(f"Requested build is unavailable: {self.build_root}")
        idx_type, legacy_source = load_idx_type()
        self.legacy_source = legacy_source
        self.entries = {}
        self.indexes = []
        for path in sorted(self.idx_root.glob("*.idx")):
            index = idx_type(path)
            index_hash = file_sha256(path)
            package_paths = {}
            count = 0
            for virtual_path, info in index.list_paths():
                volume = index.volume_name(info.volume_id)
                if volume is None:
                    raise ValueError(f"Missing volume for {path.name}:{virtual_path}")
                if volume not in package_paths:
                    package_paths[volume] = safe_child(self.pkg_root, volume)
                pkg_path = package_paths[volume]
                self.entries.setdefault(virtual_path, []).append((path, index_hash, pkg_path, info))
                count += 1
            self.indexes.append({"path": str(path), "sha256": index_hash, "resource_count": count})
        if not self.indexes:
            raise ValueError(f"No IDX files in {self.idx_root}")

    def read(self, virtual_path: str) -> tuple[bytes, dict]:
        candidates = self.entries.get(virtual_path, [])
        if len(candidates) != 1:
            raise ValueError(f"Expected one resource source for {virtual_path}, got {len(candidates)}")
        idx_path, idx_hash, pkg_path, info = candidates[0]
        payload, source = read_pkg_range(pkg_path, info)
        source.update({"idx_path": str(idx_path), "idx_sha256": idx_hash, "virtual_path": virtual_path})
        return payload, source


def replay_map_evidence(game_root: Path, build: str) -> tuple[dict, list]:
    maps = {}
    errors = []
    for path in sorted((game_root / "replays").glob("*.wowsreplay")):
        try:
            with path.open("rb") as stream:
                prefix = stream.read(12)
                if len(prefix) != 12:
                    raise ValueError("Truncated replay header")
                magic, blocks, length = struct.unpack("<III", prefix)
                if prefix[:4] != bytes.fromhex("12323411") or not 1 <= blocks <= 16 or not 0 < length <= 8 * 1024 * 1024:
                    raise ValueError("Invalid replay header structure")
                header = stream.read(length)
                if len(header) != length:
                    raise ValueError("Truncated metadata JSON")
                metadata = json.loads(header)
            version = str(metadata.get("clientVersionFromExe", ""))
            components = [part.strip() for part in version.split(",")]
            if not components or components[-1] != build:
                continue
            raw_map = str(metadata.get("mapName", ""))
            map_id = PurePosixPath(raw_map).name
            if not map_id or map_id in (".", ".."):
                raise ValueError("Missing replay map identity")
            maps.setdefault(map_id, []).append({
                "replay_path": str(path.resolve()), "metadata_sha256": sha256(header),
                "client_version": version, "map_name": raw_map,
            })
        except (OSError, ValueError, struct.error) as error:
            errors.append({"path": str(path), "error": f"{type(error).__name__}: {error}"})
    return maps, errors


def coordinate_metadata(payload: bytes) -> dict:
    root = ET.fromstring(payload)
    bounds = root.find("bounds")
    if bounds is None:
        raise ValueError("space.settings has no bounds element")
    values = {}
    for key in ("minX", "maxX", "minY", "maxY"):
        raw = bounds.attrib.get(key, bounds.findtext(key))
        if raw is None:
            raise ValueError(f"space.settings is missing bounds/{key}")
        values[key] = int(raw)
    chunk_size = root.findtext("chunkSize")
    return {
        "bounds_source": "space.settings/bounds", "bounds_raw": values,
        "bounds_unit": "engine_chunk_index", "maximum_bound_convention": "unverified",
        "axis_mapping": "unverified", "chunk_size_engine_units": float(chunk_size) if chunk_size else None,
        "chunk_size_source": "space.settings/chunkSize" if chunk_size else "not_explicit_in_source",
        "meters_per_engine_unit": None, "minimap_transform_status": "not_calibrated",
        "start_position_raw": root.findtext("startPosition", "").strip(),
        "note": "Raw grid bounds are not meters; do not derive physical distances before calibration.",
    }


def gameparams_diagnostic(payload: bytes, max_ops: int = 200000) -> dict:
    """Inspect pickle opcodes only. Never load globals, reducers, classes or bytecode."""
    decoder = zlib.decompressobj()
    unpacked = decoder.decompress(payload[::-1], MAX_GAMEPARAMS_BYTES + 1)
    if len(unpacked) > MAX_GAMEPARAMS_BYTES or decoder.unconsumed_tail:
        raise ValueError("GameParams exceeds decompression limit")
    if not decoder.eof:
        raise ValueError("Incomplete GameParams compressed stream")
    globals_seen = set()
    counts = Counter()
    complete = False
    protocol = None
    last_position = 0
    for index, (opcode, argument, position) in enumerate(pickletools.genops(unpacked)):
        if index >= max_ops:
            break
        counts[opcode.name] += 1
        last_position = position
        if opcode.name == "PROTO":
            protocol = argument
        if opcode.name == "GLOBAL":
            globals_seen.add(str(argument))
        if opcode.name == "STOP":
            complete = True
    return {
        "status": "raw_preserved_opcode_diagnostics_only", "deserialized": False,
        "decompression": "reverse bytes, then zlib", "decompressed_size_bytes": len(unpacked),
        "decompressed_sha256": sha256(unpacked), "pickle_protocol": protocol,
        "zlib_trailing_bytes_count": len(decoder.unused_data),
        "zlib_trailing_bytes_hex_prefix": decoder.unused_data[:64].hex(),
        "trailing_bytes_interpretation": "preserved in raw source; not interpreted",
        "opcode_scan_complete": complete, "scanned_opcodes": sum(counts.values()),
        "last_scanned_byte_offset": last_position, "observed_globals": sorted(globals_seen),
        "opcode_counts": dict(sorted(counts.items())),
        "limitation": "No executable pickle operations are evaluated; a readable ship catalogue is not claimed.",
    }


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract(game_root: Path, build: str, output: Path, preferred_maps=None, max_maps=8) -> dict:
    if not 1 <= max_maps <= 64:
        raise ValueError("Map extraction limit must be between 1 and 64")
    output = output.resolve()
    if output.is_relative_to(game_root.resolve()):
        raise ValueError("Output must be outside the read-only game installation")
    resources = output / "resources"
    resources.mkdir(parents=True, exist_ok=True)
    manifest = {
        "manifest_version": 1, "purpose": "P0 pinned-client resource evidence",
        "created_utc": datetime.now(timezone.utc).isoformat(), "build": build,
        "game_root": str(game_root.resolve()), "status": "running", "errors": [],
        "resources": [], "maps": [], "network_used": False,
    }
    try:
        vfs = PinnedResources(game_root, build)
        manifest["build_root"] = str(vfs.build_root)
        manifest["indexes"] = vfs.indexes
        manifest["idx_reader"] = {"path": str(vfs.legacy_source), "sha256": file_sha256(vfs.legacy_source)}

        def save(virtual_path, relative, category):
            payload, source = vfs.read(virtual_path)
            target = safe_child(resources, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            manifest["resources"].append({
                "category": category, "output_path": str(target),
                "relative_path": target.relative_to(output).as_posix(),
                "size_bytes": len(payload), "sha256": sha256(payload), "source": source,
            })
            return payload, target

        archive = vfs.build_root / "res/scripts.zip"
        with ZipFile(archive) as source_zip:
            schema_in_zip = [name for name in source_zip.namelist() if "entity_defs/" in name or name == "scripts/entities.xml"]
        manifest["scripts_zip_audit"] = {
            "path": str(archive), "sha256": file_sha256(archive),
            "schema_member_count": len(schema_in_zip), "schema_members": schema_in_zip,
            "code_executed": False,
        }
        schema_paths = sorted(path for path in vfs.entries if path.startswith("scripts/entity_defs/") or path == "scripts/entities.xml")
        if "scripts/entities.xml" not in schema_paths or "scripts/entity_defs/alias.xml" not in schema_paths:
            raise ValueError("Required entity schema files are missing")
        for path in schema_paths:
            payload, _ = save(path, "schema/" + path, "entity_schema")
            ET.fromstring(payload)
        manifest["schema"] = {
            "scripts_root": str(resources / "schema/scripts"), "file_count": len(schema_paths),
            "xml_well_formed": True, "semantic_protocol_validation": "not_performed_by_resource_probe",
        }
        print(f"Schema ready: {manifest['schema']['scripts_root']} ({len(schema_paths)} files)", flush=True)
        write_json(output / "resource_manifest.json", manifest)

        payload, _ = save("content/GameParams.data", "gameparams/GameParams.data", "game_params_raw")
        try:
            diagnostic = gameparams_diagnostic(payload)
        except (ValueError, zlib.error) as error:
            diagnostic = {"status": "raw_preserved_diagnostic_failed", "deserialized": False, "error": f"{type(error).__name__}: {error}"}
            manifest["errors"].append({"stage": "gameparams_diagnostic", **diagnostic})
        diagnostic_path = resources / "gameparams/diagnostic.json"
        write_json(diagnostic_path, diagnostic)
        manifest["gameparams"] = {**diagnostic, "diagnostic_path": str(diagnostic_path)}

        maps, header_errors = replay_map_evidence(vfs.game_root, build)
        manifest["replay_header_errors"] = header_errors
        manifest["client_versions_observed"] = sorted({entry["client_version"] for entries in maps.values() for entry in entries})
        selected = list(dict.fromkeys(name for name in (preferred_maps or PREFERRED_MAPS) if name in maps))
        selected += [name for name in sorted(maps, key=lambda item: (-len(maps[item]), item)) if name not in selected]
        selected = selected[:max_maps]
        manifest["map_selection"] = {"method": "preferred maps present in matching build headers, then frequency", "requested_preferred_maps": list(preferred_maps or PREFERRED_MAPS), "selected": selected, "available_matching_maps": sorted(maps), "limit": max_maps}
        if not selected:
            raise ValueError("No local replay metadata matches the explicitly requested client build")
        for name in selected:
            record = {"map_id": name, "replay_count": len(maps[name]), "replay_evidence": maps[name]}
            try:
                settings, _ = save(f"spaces/{name}/space.settings", f"maps/{name}/space.settings", "map_settings")
                png, _ = save(f"spaces/{name}/minimap.png", f"maps/{name}/minimap.png", "map_minimap")
                if len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
                    raise ValueError("Invalid minimap PNG header")
                record["minimap_dimensions_pixels"] = list(struct.unpack(">II", png[16:24]))
                water_path = f"spaces/{name}/minimap_water.png"
                if water_path in vfs.entries:
                    water, _ = save(water_path, f"maps/{name}/minimap_water.png", "map_water")
                    if len(water) < 24 or water[:8] != b"\x89PNG\r\n\x1a\n" or water[12:16] != b"IHDR":
                        raise ValueError("Invalid water-layer PNG header")
                    record["water_dimensions_pixels"] = list(struct.unpack(">II", water[16:24]))
                    record["water_layer_present"] = True
                else:
                    record["water_layer_present"] = False
                record["coordinates"] = coordinate_metadata(settings)
                record["status"] = "extracted_unscaled"
            except (OSError, ValueError, ET.ParseError, zlib.error) as error:
                record["status"] = "failed"
                manifest["errors"].append({"stage": "map", "map_id": name, "error": f"{type(error).__name__}: {error}"})
            manifest["maps"].append(record)
        manifest["status"] = "complete" if not manifest["errors"] else "partial"
    except Exception as error:
        manifest["status"] = "failed"
        manifest["errors"].append({"stage": "extraction", "error": f"{type(error).__name__}: {error}"})
    write_json(output / "resource_manifest.json", manifest)
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--build", required=True, help="Explicit build ID; never selects the latest build")
    parser.add_argument("--output", type=Path, required=True, help="P0 artifact directory, containing resources/ and resource_manifest.json")
    parser.add_argument("--preferred-map", action="append", help="Prioritize maps observed in exact-build replay headers; may repeat")
    parser.add_argument("--max-maps", type=int, default=8)
    args = parser.parse_args(argv)
    result = extract(args.game_root, args.build, args.output, args.preferred_map, args.max_maps)
    print(json.dumps({"status": result["status"], "resources": len(result["resources"]), "maps": len(result["maps"]), "errors": result["errors"]}, ensure_ascii=False))
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())

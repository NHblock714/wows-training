"""Installed-build scene inventory and registered, north-up native minimap artwork."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import struct

from .ordinary_replay import CURRENT, HASHES, OLD, _root


INVENTORY_BUILD = "15.11.0.13699633"
INVENTORY_NAME = "tactical-spaces-15.11.json"
INVENTORY_SHA = "77ef8a8ccb6b7dec91e80a7659474b23fe120a8f26bbd18ccc6d2ef25e3a600f"
PROFILE_NAME = "maps-15.10.json"
SCENARIOS = {
    CURRENT: ("native-map-scenarios-15.10.json", "99951833b48ce4958aa64f4c97e47d21bffb06b40b27ef4cf6ffc9e75220f165"),
    INVENTORY_BUILD: ("native-map-scenarios-15.11.json", "a73f6fbba1cac608881f8ca7b9a8e15c837ad694340c179cb63285afdc18da37"),
}
TRAINING_MODES_NAME = "training-room-modes-15.10.json"
BOUNDS_FIELDS = ("min_x", "max_x", "min_z", "max_z")


@dataclass(frozen=True)
class TacticalMap:
    map_id: str
    label: str
    label_en: str
    category_label: str
    has_minimap_pair: bool
    # Full registered artwork extent in engine x/z. This does not describe a battle boundary.
    bounds: tuple[float, float, float, float] | None
    preview_only: bool = False
    client_version: str = CURRENT

    @property
    def has_art(self) -> bool:
        """The bundled profile registers both layers against the same full-art bounds."""
        return self.bounds is not None


@dataclass(frozen=True)
class MapCatalog:
    client_version: str
    inventory_version: str
    index_count: int
    maps: tuple[TacticalMap, ...]


@dataclass(frozen=True)
class NativeMapMode:
    label: str
    code: str
    sandbox: bool


@dataclass(frozen=True)
class TrainingRoomModes:
    region: str
    complete: bool
    maps: dict[str, tuple[tuple[str, str], ...]]


def _verified_bytes(path: Path, digest: str, limit: int) -> bytes:
    try:
        with path.open("rb") as source:
            payload = source.read(limit + 1)
    except OSError as error:
        raise ValueError(f"无法读取地图资料 {path.name}") from error
    if len(payload) > limit or hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError(f"地图资料校验失败 {path.name}")
    return payload


@lru_cache(maxsize=1)
def _registered_maps():
    data = json.loads(_verified_bytes(_root() / PROFILE_NAME, HASHES[PROFILE_NAME], 128 * 1024))
    if data["version"] != CURRENT:
        raise ValueError("底图版本与场景目录不一致")
    return data["maps"]


def _category(map_id, entry):
    if entry["port_constants"]:
        return "港口配置场景"
    if entry["operation_key"]:
        return "行动关联地图"
    if map_id[:2].isdigit():
        return "编号地图"
    if map_id.startswith("Shipyard_"):
        return "造船厂场景"
    if map_id[:1] in ("e", "r") and map_id[1:3].isdigit():
        return f"{map_id[0].upper()} 系列地图"
    return "其他场景"


@lru_cache(maxsize=1)
def _scene_inventory():
    data = json.loads(_verified_bytes(_root() / INVENTORY_NAME, INVENTORY_SHA, 64 * 1024))
    if (data["client_version"] != INVENTORY_BUILD or data["coordinate_profile_version"] != CURRENT
            or data["registered_profile_sha256"] != HASHES[PROFILE_NAME]):
        raise ValueError("客户端场景清单与底图版本不一致")
    archive = data["archive"]
    if archive["client_version"] != OLD or set(archive["spaces"]) & data["spaces"].keys():
        raise ValueError("历史场景目录版本冲突")
    return data


@lru_cache(maxsize=1)
def load_map_catalog() -> MapCatalog:
    """List every indexed space, including ports and scenes without registered artwork."""
    data = _scene_inventory()
    records = _registered_maps()
    maps = []
    for map_id, entry in data["spaces"].items():
        record = records.get(map_id)
        bounds = None
        if record is not None:
            bounds = tuple(record["original_bounds_engine"][field] for field in BOUNDS_FIELDS)
        maps.append(TacticalMap(map_id, entry["zh_sg"] or map_id, entry["en"], _category(map_id, entry),
                                entry["minimap_pair"], bounds, bool(entry.get("preview_art")),
                                entry.get("coordinate_version", INVENTORY_BUILD)))
    for map_id, entry in data["archive"]["spaces"].items():
        maps.append(TacticalMap(map_id, entry["zh_sg"] or map_id, entry["en"], "历史活动场景",
                                entry["minimap_pair"], None, bool(entry.get("preview_art")), OLD))
    for map_id, entry in data["retired"].items():
        maps.append(TacticalMap(map_id, entry["zh_sg"] or map_id, entry["en"], _category(map_id, entry),
                                entry["minimap_pair"], None, bool(entry.get("preview_art")), CURRENT))
    return MapCatalog(data["coordinate_profile_version"], data["client_version"], data["index_count"], tuple(maps))


def _read_png(relative, digest, size):
    root = _root().resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("地图图层超出资料目录")
    raw = _verified_bytes(path, digest, 1024 * 1024)
    if (raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR"
            or list(struct.unpack_from(">II", raw, 16)) != size):
        raise ValueError(f"底图图层尺寸不符 {path.name}")
    return raw


def read_map_art(map_id: str) -> tuple[bytes, bytes]:
    """Read the registered water and land PNGs in painter order. Unknown or damaged art raises ValueError."""
    record = _registered_maps().get(map_id)
    if record is None:
        raise ValueError("此场景缺少已配准的底图")
    def layer(field, dimensions):
        return _read_png(record["source_paths"][field], record["source_hashes"][field], record[dimensions])

    return layer("map_water", "water_dimensions_pixels"), layer("map_minimap", "minimap_dimensions_pixels")


def read_map_preview(map_id: str) -> tuple[bytes, bytes]:
    """Read native imagery where the battle coordinate transform cannot be established."""
    data = _scene_inventory()
    scene = data["spaces"].get(map_id) or data["archive"]["spaces"].get(map_id) or data["retired"].get(map_id, {})
    record = scene.get("preview_art")
    if record is None:
        raise ValueError("此场景缺少可预览的小地图原图")
    water, land = record["map_water"], record["map_minimap"]
    return (_read_png(water["path"], water["sha256"], water["size"]),
            _read_png(land["path"], land["sha256"], land["size"]))


@lru_cache(maxsize=2)
def load_native_map_modes(build=INVENTORY_BUILD) -> dict[str, tuple[NativeMapMode, ...]]:
    """Client-declared scenario membership, independent from verified capture geometry."""
    name, digest = SCENARIOS[build]
    data = json.loads(_verified_bytes(_root() / name, digest, 128 * 1024))
    if data["schema_version"] != 1 or data["build"] != build:
        raise ValueError("客户端模式资料版本不符")
    return {map_id: tuple(NativeMapMode(mode["label"], mode["scenario"],
                                       mode["field"] == "sandboxScenariosByMap") for mode in rows)
            for map_id, rows in data["maps"].items()}


def load_training_room_modes() -> TrainingRoomModes | None:
    """Read an optional region-specific catalog produced from the real room selector."""
    try:
        with (_root() / TRAINING_MODES_NAME).open("rb") as source:
            raw = source.read(256 * 1024 + 1)
    except FileNotFoundError:
        return None
    if len(raw) > 256 * 1024:
        raise ValueError("训练房模式目录超出长度上限")
    data = json.loads(raw)
    source = data["source"]
    if (data["schema_version"] != 1 or data["build"] != CURRENT
            or source["collection"] != "CC.mapInfo/available.sorted"
            or source["kind"] != "operator_selector_snapshot"
            or source["region"] not in ("ASIA", "EU", "NA")
            or type(source["complete"]) is not bool or not isinstance(data["maps"], dict)):
        raise ValueError("训练房模式资料的版本或来源不符")
    known_events = load_native_map_modes(CURRENT)
    maps = {}
    for map_id, rows in data["maps"].items():
        if not isinstance(rows, list):
            raise ValueError("训练房模式列表格式无效")
        events = {mode.code.casefold() for mode in known_events.get(map_id, ())}
        pairs = []
        for row in rows:
            scenario, label = row["scenario"], row["label"]
            if not isinstance(scenario, str) or not isinstance(label, str) or not scenario or not label:
                raise ValueError("训练房模式名称格式无效")
            if scenario.casefold() not in events:
                pairs.append((scenario, label))
        if pairs:
            maps[map_id] = tuple(pairs)
    return TrainingRoomModes(source["region"], source["complete"], maps)


def training_map_pool(catalog, modes: TrainingRoomModes | None = None) -> tuple[TacticalMap, ...]:
    """Select confirmed training maps, with a provisional ordinary PvP pool offline."""
    observed = modes.maps if modes is not None else {}
    maps = []
    for entry in catalog.maps:
        if (entry.client_version != catalog.client_version or not entry.has_art
                or entry.category_label in ("行动关联地图", "港口配置场景", "造船厂场景")):
            continue
        # The original Ridge remains in the assets for Aegis. Riposte is a regular PvP map.
        candidate = ((entry.category_label == "编号地图" and entry.map_id != "37_Ridge")
                     or entry.map_id == "r01_military_navigation")
        if entry.map_id in observed or (candidate and not (modes and modes.complete)):
            maps.append(entry)
    return tuple(maps)

"""Build matching ship names, module parameters and upgrade coefficients from GameParams."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams
from prepare_ordinary_maps import translations
from prepare_ship_traits import BUILDS, agreed, reasonable


def agreed_records(tables):
    first, *others = tables
    return {key: value for key, value in first.items() if all(t.get(key) == value for t in others)}


def label(entry, locales):
    internal_name = entry.get("name", "").upper()
    keys = [f"IDS_{entry.get('index', '')}", f"IDS_TITLE_{internal_name}"]
    for locale in locales:
        for key in keys:
            name = locale.get(key)
            if name and "\ufffd" not in name and len(name) <= 72 and not re.search(r"[<>\r\n]", name):
                return name
    return None


def measured_components(ship, layout):
    # Match the component type of the chosen Unit. Hull may also nominate the
    # gun layout, and a separately installed artillery Unit takes precedence.
    components = fields(layout.get("components"))
    result = {}
    hulls = [fields(ship.get(name)) for name in components.get("hull", ())]
    for native, key, lo, hi in (("health", "max_hp", 1, 1e6), ("visibilityFactor", "detect", .05, 100),
                               ("visibilityFactorByPlane", "air_detect", .05, 100),
                               ("maxSpeed", "speed", 1, 100), ("rudderTime", "rudder", .1, 120)):
        value = agreed(hull.get(native) for hull in hulls)
        if reasonable(value, lo, hi):
            result[key] = value
    artillery = [fields(ship.get(name)) for name in components.get("artillery", ())]
    mounts = [fields(mount) for group in artillery for mount in group.values()
              if "barrelDiameter" in fields(mount)]
    reload = agreed(mount.get("shotDelay") for mount in mounts)
    if reasonable(reload, .1, 180):
        result["reload"] = reload
    range_m = agreed(group.get("maxDist") for group in artillery)
    if reasonable(range_m, 500, 50000):
        result["range"] = range_m / 1000
    fire_control = [fields(ship.get(name)) for name in components.get("fireControl", ())]
    multiplier = agreed(group.get("maxDistCoef") for group in fire_control)
    if reasonable(multiplier, .5, 2):
        result["range_factor"] = multiplier
    return result


def ship_record(ship, params, locales):
    units = {}
    for key, value in fields(ship.get("ShipUpgradeInfo")).items():
        layout = fields(value)
        group = layout.get("ucType")
        unit = fields(params.get(key))
        unit_id = unit.get("id")
        if group not in ("_Hull", "_Artillery", "_Suo") or type(unit_id) is not int:
            continue
        stats = measured_components(ship, layout)
        if stats:
            units[str(unit_id)] = {"group": group, **stats}
    return {"display_name": label(ship, locales), "units": units}


def upgrade_record(entry, locales):
    modifiers = {}
    for key, raw in fields(entry.get("modifiers")).items():
        if reasonable(raw, -1e6, 1e6):
            modifiers[key] = raw
        elif isinstance(raw, dict) and all(reasonable(value, -1e6, 1e6) for value in raw.values()):
            modifiers[key] = raw
    return {"display_name": label(entry, locales), "slot": entry.get("slot"), "modifiers": modifiers}


def generate(game, version):
    resources = PinnedResources(game, version.split(".")[-1])
    raw, source = resources.read("content/GameParams.data")
    tables, diagnostics = load_gameparams(raw)
    mo = [resources.build_root / "res/texts" / lang / "LC_MESSAGES/global.mo" for lang in ("zh_sg", "en")]
    locales = [translations(path, "IDS_") for path in mo]
    ships, upgrades = [], []
    for params in tables.values():
        local_ships, local_upgrades = {}, {}
        for value in params.values():
            entry = fields(value)
            kind = fields(entry.get("typeinfo")).get("type")
            identifier = entry.get("id")
            if type(identifier) is not int:
                continue
            if kind == "Ship":
                local_ships[str(identifier)] = ship_record(entry, params, locales)
            elif kind == "Modernization":
                local_upgrades[str(identifier)] = upgrade_record(entry, locales)
        ships.append(local_ships)
        upgrades.append(local_upgrades)
    return {"version": version, "gameparams_sha256": diagnostics["source_sha256"],
            "resource_index_sha256": source["idx_sha256"],
            "localization_sha256": [hashlib.sha256(path.read_bytes()).hexdigest() for path in mo],
            "ships": agreed_records(ships), "upgrades": agreed_records(upgrades)}


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--game", type=Path, required=True)
    args.add_argument("--version", choices=sorted(BUILDS), required=True)
    args.add_argument("--output", type=Path, required=True)
    config = args.parse_args()
    document = generate(config.game, config.version)
    config.output.write_text(json.dumps(document, ensure_ascii=False, sort_keys=True,
                                        separators=(",", ":"), allow_nan=False) + "\n", encoding="utf-8")
    print(config.version, len(document["ships"]), len(document["upgrades"]), hashlib.sha256(config.output.read_bytes()).hexdigest())

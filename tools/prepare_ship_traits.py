"""Extract ship traits agreed across a build's regional GameParams tables."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from extract_resources import PinnedResources
from extract_ship_catalog import fields, load_gameparams


BUILDS = {"15.9.0.13357625", "15.10.0.13533378", "15.11.0.13699633"}
ABILITIES = {"speedBoosters", "artilleryBoosters", "torpedoBoosters", "auxTorpBooster", "smokeGenerator",
             "sonar", "rls", "regenCrew", "fighter", "scout", "submarineLocator", "airDefenseDisp"}


def component_names(ship, group):
    return sorted({name for upgrade in fields(ship.get("ShipUpgradeInfo")).values()
                   for name in fields(fields(upgrade).get("components")).get(group, ())
                   if isinstance(name, str)})


def agreed(values):
    distinct = set(values)
    return next(iter(distinct)) if len(distinct) == 1 and None not in distinct else None


def reasonable(value, lower, upper):
    return type(value) in (int, float) and math.isfinite(value) and lower <= value <= upper


def ship_record(ship, info, params):
    result = {key: info.get(key) for key in ("species", "nation")}
    result["tier"] = ship.get("level")
    hulls = [fields(ship.get(name)) for name in component_names(ship, "hull")]
    for field, label, lower, upper in (("maxSpeed", "speed", 1, 100), ("rudderTime", "rudder", 0.1, 120)):
        value = agreed(hull.get(field) for hull in hulls)
        if reasonable(value, lower, upper):
            result[label] = round(value, 2)
    artillery = [fields(ship.get(name)) for name in component_names(ship, "artillery")]
    mounts = [fields(mount) for armament in artillery for mount in armament.values()
              if "barrelDiameter" in fields(mount)]
    diameter = agreed(mount.get("barrelDiameter") for mount in mounts)
    delay = agreed(mount.get("shotDelay") for mount in mounts)
    ammo = agreed(tuple(sorted({str(fields(params.get(name)).get("ammoType")) for name in mount.get("ammoList", ())}))
                  for mount in mounts)
    if reasonable(diameter, 0.01, 1):
        result["caliber"] = round(diameter * 1000)
    if reasonable(delay, 0.1, 180):
        result["reload"] = round(delay, 2)
    if ammo and set(ammo) <= {"AP", "HE", "CS"}:
        result["ammo"] = list(ammo)

    base_abilities = fields(ship.get("ShipAbilities"))
    regional_groups = [fields(fields(value)["ShipAbilities"]) for value in ship.values() if "ShipAbilities" in fields(value)]
    groups = [base_abilities, *regional_groups]
    slots = []
    for group in groups:
        slot_choices = []
        for slot in group.values():
            choices = []
            for ability, variant in fields(slot).get("abils", ()):
                definition = fields(fields(params.get(ability)).get(variant))
                name = definition.get("consumableType")
                duration = definition.get("workTime")
                # Keep other choices in the slot so we don't turn this option into a guaranteed loadout.
                if not isinstance(name, str):
                    name = ""
                choices.append((name, duration if reasonable(duration, 0.1, 1000) else None))
            if choices and any(name in ABILITIES for name, _ in choices):
                slot_choices.append(tuple(sorted(set(choices), key=repr)))
        slots.append(tuple(sorted(set(slot_choices), key=repr)))
    matching_slots = agreed(slots)
    if matching_slots:
        result["abilities"] = [list(slot) for slot in matching_slots]
    return result


def generate(game, version):
    resources = PinnedResources(game, version.split(".")[-1])
    raw, source = resources.read("content/GameParams.data")
    root, diagnostics = load_gameparams(raw)
    tables = []
    for params in root.values():
        ships = {}
        for value in params.values():
            ship = fields(value)
            info = fields(ship.get("typeinfo"))
            identifier = ship.get("id")
            if info.get("type") != "Ship" or type(identifier) is not int:
                continue
            if identifier in ships:
                raise ValueError(f"Duplicate ship parameter identifier {identifier}")
            ships[identifier] = ship_record(ship, info, params)
        tables.append(ships)
    records = {}
    for ship_id in sorted(set.intersection(*(set(table) for table in tables))):
        primary = tables[0][ship_id]
        record = {key: value for key, value in primary.items()
                  if value is not None and all(table[ship_id].get(key) == value for table in tables[1:])}
        if record:
            records[str(ship_id)] = record
    return {"version": version, "gameparams_sha256": diagnostics["source_sha256"],
            "resource_index_sha256": source["idx_sha256"], "regions": sorted(root), "ships": records}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--game", type=Path, required=True)
    cli.add_argument("--version", choices=sorted(BUILDS), required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    dataset = generate(args.game, args.version)
    raw = (json.dumps(dataset, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    args.output.write_bytes(raw)
    print(f"{dataset['version']}  {len(dataset['ships'])} ships  SHA-256 {hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    main()

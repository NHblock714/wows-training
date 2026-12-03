"""Statically prove 15.9 geometry expressions without executing client code."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from extract_player_schema import as_bytes, decrypt_pyc, instruction_at, json_value, paired_class_code, walk_code
from extract_ship_catalog import fields, load_gameparams


VERSION = "15.9.0.13357625"
BUILD = "13357625"
MEMBERS = {
    "border": "scripts/MapBorderDef.pyc",
    "space": "scripts/m68640e45/mc7311723.pyc",
    "junk": "scripts/Junk.pyc",
    "units": "scripts/md27242e4.pyc",
    "consumer": "scripts/mcb5884c1/minimap/MinimapSystem.pyc",
    "battle_logic": "scripts/BattleLogic.pyc",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def labeled_instruction(code, pc):
    item = instruction_at(code, pc)
    op, arg = item["opcode"], item["argument"]
    if op in {"LOAD_GLOBAL", "LOAD_NAME", "LOAD_ATTR", "STORE_NAME", "STORE_ATTR", "IMPORT_NAME", "IMPORT_FROM"}:
        item["symbol"] = code.co_names[arg]
    elif op in {"LOAD_FAST", "STORE_FAST"}:
        item["symbol"] = code.co_varnames[arg]
    elif op == "LOAD_CONST":
        item["constant"] = json_value(code.co_consts[arg])
    return item


def reachable_trace(code):
    pending, visited, result = [0], set(), []
    while pending:
        pc = pending.pop()
        while pc not in visited:
            visited.add(pc)
            item = labeled_instruction(code, pc)
            result.append(item)
            op, arg, pc = item["opcode"], item["argument"], item["next"]
            if op == "JUMP_ABSOLUTE":
                pc = arg
            elif op == "JUMP_FORWARD":
                pc += arg
            elif op in {"POP_JUMP_IF_FALSE", "POP_JUMP_IF_TRUE", "JUMP_IF_FALSE_OR_POP", "JUMP_IF_TRUE_OR_POP"}:
                pending.append(arg)
            elif op in {"FOR_ITER", "SETUP_LOOP", "SETUP_EXCEPT", "SETUP_FINALLY"}:
                pending.append(pc + arg)
            elif op in {"RETURN_VALUE", "RAISE_VARARGS", "STOP_CODE"}:
                break
    return sorted(result, key=lambda item: item["offset"])


def class_method(module, class_name, method_name):
    path, body = paired_class_code(module, class_name)
    pc, visited, last_code, made_code = 0, set(), None, None
    while pc not in visited:
        visited.add(pc)
        item = instruction_at(body, pc)
        op, arg, pc = item["opcode"], item["argument"], item["next"]
        if op == "JUMP_ABSOLUTE":
            pc = arg
        elif op == "JUMP_FORWARD":
            pc += arg
        elif op == "LOAD_CONST":
            value = body.co_consts[arg]
            last_code = (f"{path}.co_consts[{arg}]", value) if hasattr(value, "co_code") else None
        elif op == "MAKE_FUNCTION":
            made_code = last_code
        elif op == "STORE_NAME":
            if body.co_names[arg] == method_name:
                if made_code is None:
                    raise ValueError(f"Method has no static code binding: {class_name}.{method_name}")
                return made_code
            made_code = None
        elif op == "RETURN_VALUE":
            break
        elif "JUMP_IF" in op:
            raise ValueError("Conditional class construction is not supported")
    raise ValueError(f"Missing method: {class_name}.{method_name}")


def symbolic_expression(code, allow_valid_gameparams_branch=False):
    """Build expression trees only; CALL_FUNCTION creates a node, never a call."""
    stack, local, attrs, trace, visited = [], {}, {}, [], set()
    pc = 0
    while pc not in visited:
        visited.add(pc)
        item = labeled_instruction(code, pc)
        trace.append(item)
        op, arg, pc = item["opcode"], item["argument"], item["next"]
        if op == "JUMP_ABSOLUTE":
            pc = arg
        elif op == "JUMP_FORWARD":
            pc += arg
        elif op == "LOAD_FAST":
            name = code.co_varnames[arg]
            stack.append(local.get(name, ["local", name]))
        elif op == "STORE_FAST":
            local[code.co_varnames[arg]] = stack.pop()
        elif op == "LOAD_GLOBAL":
            stack.append(["global", code.co_names[arg]])
        elif op == "LOAD_CONST":
            value = code.co_consts[arg]
            if hasattr(value, "co_code"):
                raise ValueError("Function objects are outside expression analysis")
            stack.append(json_value(value))
        elif op == "LOAD_ATTR":
            base = stack.pop()
            name = code.co_names[arg]
            stack.append(attrs[name] if base == ["local", "self"] and name in attrs else ["attr", base, name])
        elif op == "STORE_ATTR":
            base, value = stack.pop(), stack.pop()
            if base != ["local", "self"]:
                raise ValueError("Only symbolic self attribute assignments are supported")
            attrs[code.co_names[arg]] = value
        elif op in {"BINARY_ADD", "BINARY_SUBTRACT", "BINARY_MULTIPLY", "BINARY_DIVIDE"}:
            right, left = stack.pop(), stack.pop()
            stack.append([{ "BINARY_ADD": "add", "BINARY_SUBTRACT": "sub", "BINARY_MULTIPLY": "mul", "BINARY_DIVIDE": "div"}[op], left, right])
        elif op == "UNARY_NEGATIVE":
            stack.append(["neg", stack.pop()])
        elif op == "BINARY_SUBSCR":
            index, value = stack.pop(), stack.pop()
            stack.append(value[1][index] if isinstance(value, list) and value[:1] == ["tuple"] and isinstance(index, int) else ["getitem", value, index])
        elif op == "BUILD_TUPLE":
            values = stack[-arg:] if arg else []
            if arg:
                del stack[-arg:]
            stack.append(["tuple", values])
        elif op == "CALL_FUNCTION":
            if arg > 255:
                raise ValueError("Keyword calls are outside expression analysis")
            args = stack[-arg:] if arg else []
            if arg:
                del stack[-arg:]
            function = stack.pop()
            stack.append(["call", function, args])
        elif op == "POP_JUMP_IF_TRUE" and allow_valid_gameparams_branch:
            condition = stack.pop()
            expected = ["call", ["attr", ["global", "GameParams"], "get"], [["attr", ["local", "self"], "paramsId"]]]
            if condition != expected:
                raise ValueError("Only the explicit successful GameParams lookup branch is permitted")
            pc = arg
        elif op == "RETURN_VALUE":
            return {"expression": stack.pop(), "self_attributes": attrs, "trace": trace}
        else:
            raise ValueError(f"Unsupported symbolic expression opcode: {op}")
    raise ValueError("Cycle found while reading a geometry expression")


def verify_formulas(modules):
    evidence = {}
    path, border_method = class_method(modules["border"], "MapBorder", "getMapBorder")
    border = symbolic_expression(border_method, allow_valid_gameparams_branch=True)
    param = ["call", ["attr", ["global", "GameParams"], "get"], [["attr", ["local", "self"], "paramsId"]]]
    center = lambda axis: ["attr", ["attr", ["local", "self"], "position"], axis]
    half = lambda axis: ["div", ["attr", param, axis], 2]
    vector = lambda sign: ["call", ["global", "Vector3"], [[sign, center("x"), half("width")], ["neg", ["global", "MAX_MAP_HEIGHT"]] if sign == "sub" else ["global", "MAX_MAP_HEIGHT"], [sign, center("z"), half("height")]]]
    if border["expression"] != ["tuple", [vector("sub"), vector("add")]]:
        raise ValueError("MapBorder formula differs from position +/- half dimensions")
    evidence["map_border"] = {"member": MEMBERS["border"], "method": "MapBorder.getMapBorder", "code_path": path, **border}

    path, initializer = class_method(modules["space"], "SpaceSizeUtils", "__init__")
    init = symbolic_expression(initializer)
    def axis(source, corner, index):
        return ["getitem", ["getitem", ["call", ["attr", ["global", "Junk"], source], [["local", "spaceID"]]], corner], index]
    for prefix, source in (("", "getMapBorder"), ("Original", "getOriginalMapBorder")):
        expected = {
            f"_SpaceSizeUtils__space{prefix}X": axis(source, 1, 0),
            f"_SpaceSizeUtils__space{prefix}Y": axis(source, 0, 2),
            f"_SpaceSizeUtils__space{prefix}Width": ["sub", axis(source, 0, 0), axis(source, 1, 0)],
            f"_SpaceSizeUtils__space{prefix}Height": ["sub", axis(source, 1, 2), axis(source, 0, 2)],
        }
        for key, value in expected.items():
            if init["self_attributes"].get(key) != value:
                raise ValueError(f"Unexpected space coordinate source: {key}")
    evidence["space_initializer"] = {"member": MEMBERS["space"], "method": "SpaceSizeUtils.__init__", "code_path": path, **init}

    path, normalizer = class_method(modules["space"], "SpaceSizeUtils", "fromPositionToPercentsFast")
    normalization = symbolic_expression(normalizer)
    attr = lambda suffix: ["attr", ["local", "self"], "_SpaceSizeUtils__space" + suffix]
    expected = ["tuple", [
        ["div", ["sub", ["local", "posX"], attr("X")], attr("Width")],
        ["div", ["sub", ["local", "posZ"], attr("Y")], attr("Height")],
    ]]
    if normalization["expression"] != expected:
        raise ValueError("SpaceSizeUtils normalization formula changed")
    evidence["space_normalization"] = {"member": MEMBERS["space"], "method": "SpaceSizeUtils.fromPositionToPercentsFast", "code_path": path, **normalization}

    # Native imports and native bounds providers are evidence of unresolved values.
    units = reachable_trace(modules["units"])
    constants = {}
    by_offset = {entry["offset"]: entry for entry in units}
    for entry in units:
        following = by_offset.get(entry["next"])
        if entry["opcode"] == "LOAD_CONST" and following and following["opcode"] == "STORE_NAME" and following.get("symbol") == "KM_TO_M":
            constants["KM_TO_M"] = entry["constant"]
    if constants.get("KM_TO_M") != 1000.0:
        raise ValueError("Could not prove the KM_TO_M literal")
    imported = [entry for entry in units if entry["opcode"] == "IMPORT_FROM" and entry.get("symbol") in {"BW_TO_BALLISTIC", "BALLISTIC_TO_BW", "BW_TO_SHIP", "SHIP_TO_BW"}]
    if len(imported) != 4 or not any(entry["opcode"] == "IMPORT_NAME" and entry.get("symbol") == "BigWorld" for entry in units):
        raise ValueError("Native unit constant imports changed")
    evidence["unit_constants"] = {"member": MEMBERS["units"], "KM_TO_M": constants["KM_TO_M"], "native_import_trace": imported, "native_values": "unknown"}
    evidence["native_bounds"] = []
    for path, code in walk_code(modules["junk"]):
        if "Lesta" in code.co_names and any(name in code.co_names for name in ("getMapBorder", "getOriginalMapBorder", "getChunkFreeSpace", "setMapBorder")) and path != "module":
            evidence["native_bounds"].append({"member": MEMBERS["junk"], "code_path": path, "symbols": list(code.co_names), "trace": reachable_trace(code)})
    evidence["consumers"] = []
    for label in ("consumer", "battle_logic"):
        for path, code in walk_code(modules[label]):
            if path != "module" and ("relativeMargin" in code.co_names or "getMapBorder" in code.co_names and "setMapBorder" in code.co_names):
                evidence["consumers"].append({"member": MEMBERS[label], "code_path": path, "symbols": list(code.co_names), "trace": reachable_trace(code)})
    return evidence


def extract(scripts_zip: Path, resource_manifest: Path, output: Path, docs: Path | None = None,
            background_schema: Path | None = None, units_schema: Path | None = None):
    manifest_bytes = resource_manifest.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("build") != BUILD or manifest.get("status") != "complete":
        raise ValueError("A complete resource manifest for build 13357625 is required")
    archive_hash = digest(scripts_zip.read_bytes())
    if archive_hash != manifest["scripts_zip_audit"]["sha256"] or scripts_zip.resolve() != Path(manifest["scripts_zip_audit"]["path"]).resolve():
        raise ValueError("scripts.zip differs from the pinned resource manifest")
    if background_schema is None or units_schema is None:
        raise ValueError("Geometry schema v2 requires native background and unit evidence")
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from wows_training.background import load_background_schema
    from wows_training.units import load_units_schema
    background = load_background_schema(background_schema)
    if (background.get("native_tuple_order") != "max_min"
            or background.get("source_archive_sha256") != archive_hash):
        raise ValueError("Native tuple order or background archive provenance is invalid")
    units = load_units_schema(units_schema, VERSION,
                              expected_executable_sha256=background["source_executable_sha256"],
                              expected_archive_sha256=archive_hash)
    background_binding = {"path": str(background_schema.resolve()), "sha256": digest(background_schema.read_bytes())}
    units_binding = {"path": str(units_schema.resolve()), "sha256": digest(units_schema.read_bytes())}
    if output.resolve().is_relative_to(Path(manifest["game_root"]).resolve()):
        raise ValueError("Output must not modify the game installation")
    modules, sources = {}, []
    with ZipFile(scripts_zip) as archive:
        for label, member in MEMBERS.items():
            raw = archive.read(member)
            module, diagnostic = decrypt_pyc(raw)
            modules[label] = module
            sources.append({"member": member, "sha256": digest(raw), "length": len(raw), "decryption": diagnostic})
    formulas = verify_formulas(modules)
    params_record = next(record for record in manifest["resources"] if record["category"] == "game_params_raw")
    params_bytes = Path(params_record["output_path"]).read_bytes()
    if digest(params_bytes) != params_record["sha256"]:
        raise ValueError("GameParams hash differs from resource manifest")
    params, params_diagnostic = load_gameparams(params_bytes)
    borders = {}
    for key, raw in params[""].items():
        value = fields(raw)
        typeinfo = fields(value.get("typeinfo"))
        if typeinfo.get("species") != "MapBorder":
            continue
        identifier = value.get("id")
        if not isinstance(identifier, int) or any(not isinstance(value.get(axis), (int, float)) or value[axis] <= 0 for axis in ("width", "height")):
            raise ValueError(f"Invalid MapBorder definition: {key}")
        borders[str(identifier)] = {"id": identifier, "name": key, "width_engine": value["width"], "height_engine": value["height"], "model": value.get("model"), "region": "global"}
        asia_value = fields(params.get("ASIA", {}).get(key))
        if any(asia_value.get(field) != value.get(field) for field in ("id", "width", "height")):
            raise ValueError(f"Global and ASIA MapBorder definitions differ: {key}")
    if "4289513392" not in borders or "4287416240" not in borders:
        raise ValueError("Observed replay border IDs are absent from the target build")
    schema = {
        "schema_version": 2, "status": "statically_verified_native_geometry", "client_version": VERSION,
        "build": BUILD, "game_execution": False,
        "source_archive": str(scripts_zip.resolve()), "source_archive_sha256": archive_hash,
        "resource_manifest": str(resource_manifest.resolve()), "resource_manifest_sha256": digest(manifest_bytes),
        "sources": sources, "gameparams_source": {"path": params_record["output_path"], "sha256": digest(params_bytes), "decoded_sha256": params_diagnostic["decoded_sha256"]},
        "verified": {"map_border_formula": True, "space_normalization_formula": True, "global_asia_border_definitions_equal": True, "native_tuple_order": True, "png_alignment": True, "runtime_crosscheck": False, "meters_per_engine_unit": True, "chunk_size_default": True, "native_viewport_equals_configured_border": False, "native_viewport_equality_requires_containment": True, "independent_screenshot_validation": False},
        "map_borders": dict(sorted(borders.items())),
        "projection": {"convention": "SpaceSizeUtils.native_max_min_return", "native_tuple_order": "max_min", "u": "(x - min_x) / (max_x - min_x)", "v": "(max_z - z) / (max_z - min_z)", "positive_x_direction": "right", "positive_z_direction": "up", "clamp": False, "scope": "Native max/min tuple order reconciled with SpaceSizeUtils and minimap GUI"},
        "units": {"coordinate_unit": "engine", "KM_TO_M": units["world_distance"]["km_to_m"], "meters_per_engine_unit": units["world_distance"]["meters_per_engine_unit"], "native_provider": "BigWorld", "distance_domain": "client_displayed_world_distance", **{name: record["value"] for name, record in units["native_constants"].items()}},
        "background": {"bounds": "per-map background binding", "axis_alignment": "+X_right_+Z_up", "source_provider": "Native Lesta bounds plus SpaceSizeUtils and minimap GUI", "note": "Full texture bounds and contained configured viewport are validated separately."},
        "background_binding": background_binding, "units_binding": units_binding,
        "map_settings": [{"map_id": record["map_id"], "coordinates": record["coordinates"], "minimap_dimensions_pixels": record["minimap_dimensions_pixels"]} for record in manifest["maps"]],
        "map_resource_sources": [record for record in manifest["resources"] if record["category"] in {"map_settings", "map_minimap", "map_water"}],
        "evidence": formulas,
        "limitations": ["Use actual decoded mapBorder updates at the relevant replay time; never select a border solely by map name.", "Configured viewport and original texture bounds are separate, even when numerically equal.", "Native configured-viewport equality is used only for contained rectangles; rejected configurations are not clamped.", "Version 1 axis inference was wrong because it substituted the Python setter tuple order for the native getter tuple order; version 1 profiles are rejected.", "Only the pinned single identity-transform map path is verified; independent screenshot and multi-view validation remain pending.", "The scale is client-displayed world distance, not ship physics, velocity or raw packed minimap coordinates."],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if docs is not None:
        docs.parent.mkdir(parents=True, exist_ok=True)
        rows = "\n".join(f"| {identifier} | {entry['name']} | {entry['width_engine']:g} | {entry['height_engine']:g} |" for identifier, entry in sorted(borders.items()))
        docs.write_text(f"""# P0 地图坐标证据 v2

目标客户端固定为 `{VERSION}`。本轮将 Python 表达式与本机原生接口、GUI 图层变换及单位注册链对应，未执行游戏代码。完整来源和静态指令保存在 geometry、background、units 三份 profile。

v1 曾把 Python 配置对象的 min/max 返回顺序直接用于原生读取接口，导致归一化轴向相反。原生包装函数实际返回 max/min；v2 修正为 +X 向右、+Z 向上，并拒绝加载 v1 缓存。配置边界和原始回放坐标本身不改写。

## 已证明的可玩边界

`MapBorderDef.MapBorder.getMapBorder` 按实际 paramsId 查询 GameParams，再返回 `position.x ± width/2`、`position.z ± height/2`。`BattleLogic.onEnterWorld` 将结果传给 `Junk.setMapBorder`。原始坐标继续保留引擎单位；显示距离由独立单位 profile 转换。

| paramsId | GameParams 条目 | 宽 | 高 |
|---|---|---:|---:|
{rows}

全球和 ASIA 的上述 ID、宽、高一致。必须使用回放对应时刻实际收到的 `mapBorder`，保留更新时刻和包偏移；不能根据地图名或初始默认值选边界。

原生 setter 外扩两格并验证配置位于完整格网内，读取时再减去同样的留白。有效且位于原始可玩范围内的配置能逐值还原；越界配置被拒绝，不自动裁剪。原始 PNG 范围与缩小后的可玩视口仍分别保存。

## 已证明的归一化约定

`SpaceSizeUtils` 接收的是原生 max/min 元组，因此起点为 `(minX,maxZ)`，有符号宽高分别为 `maxX-minX` 和 `minZ-maxZ`。正确归一化为：

```text
u = (x - minX) / (maxX - minX)
v = (maxZ - z) / (maxZ - minZ)
```

正 x 向右、正 z 向上。原生格网读取证明默认 chunkSize=100、最大格子编号包含在范围内、每侧内缩两格。`MinimapSystem` 与 `minimap.unbound` 的缩放和偏移将原始 PNG 与可玩视口对应；水层先绘制，陆地图按 alpha 覆盖。

`background.world_to_png` 与逆变换使用原始 PNG 矩形；缩小视口使用原图裁剪变换，不拉伸整张图替代裁剪。当前证据限定标准单个 identity mapping，调用端核对回放 Map 包及资源哈希后启用。

## 米制与适用边界

- 原生 BigWorld 的 BW_TO_BALLISTIC=30 已与客户端世界位置距离显示链核对，1 引擎世界距离单位对应 30 个游戏显示米。
- BW_TO_SHIP=15 属于另一个物理域，不用于地图距离；速度、弹道时间、像素及未解码小地图整数不自动使用 30。
- 当前未做独立玩家截图、岛屿地标配准或多视角核对。非标准变换、多 mapping、旋转小地图仍拒绝默认套用。
- 旧 profile、资源/EXE 哈希漂移或未记录地图一律拒绝或保持该能力不可用。

## 接口

`geometry` 保留配置框和画布正反变换；`background` 提供原始 PNG 正反投影与可玩裁剪；`units` 提供限定用途的米制正反换算。geometry 的兼容入口通过带 SHA256 的绑定转入后两者。

详见 [底图贴合证据](P0_底图贴合证据.md) 和 [米制换算证据](P0_米制换算证据.md)。
""", encoding="utf-8")
    return schema


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts-zip", type=Path, required=True)
    parser.add_argument("--resource-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--docs", type=Path)
    parser.add_argument("--background-schema", type=Path, required=True)
    parser.add_argument("--units-schema", type=Path, required=True)
    args = parser.parse_args(argv)
    result = extract(args.scripts_zip, args.resource_manifest, args.output, args.docs, args.background_schema, args.units_schema)
    print(json.dumps({"status": result["status"], "map_borders": len(result["map_borders"]), "ids": list(result["map_borders"]), "meters_per_engine_unit": result["units"]["meters_per_engine_unit"], "native_tuple_order": result["projection"]["native_tuple_order"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

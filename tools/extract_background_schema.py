"""Prove PNG bounds from pinned client PE instructions, Python bytecode and GUI."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import capstone
import pefile

from extract_player_schema import decrypt_pyc, instruction_at, json_value, walk_code
from extract_resources import PinnedResources

VERSION = "15.9.0.13357625"
EXE_HASH = "48dd69c535cd733909d78f8c4d202c86d562845f6431607de3a08945c5226d6f"
ZIP_HASH = "260ed43948ae8dbe30ebbf22932bac1c5237e50c9a6cc39a020ec328c78698db"
BASE = 0x140000000
GUI_PATH = "gui/unbound2/pc/battle/minimap/minimap.unbound"
PYTHON_MEMBERS = (
    "scripts/Junk.pyc", "scripts/m68640e45/mc7311723.pyc",
    "scripts/mcb5884c1/minimap/MinimapSystem.pyc",
    "scripts/ReplayPlayer/Managers/ReplayContollers/SpaceLoader.pyc",
)
NATIVE_RANGES = {
    "register_original_map_border": (0x31340, 0x31413),
    "register_map_border": (0x31180, 0x31253),
    "register_chunk_free_space": (0x30C40, 0x30D13),
    "original_bounds_arithmetic": (0x3AA8C0, 0x3AA97B),
    "original_wrapper_call": (0x3ADF64, 0x3ADF7F),
    "original_wrapper_tuple": (0x3AE018, 0x3AE034),
    "playable_bounds_read": (0x3AD324, 0x3AD3C0),
    "playable_wrapper_tuple": (0x3AD49D, 0x3AD4C6),
    "chunk_free_space": (0x3AA7C7, 0x3AA7FE),
    "chunk_setting_and_default": (0x8ECB9A, 0x8ECC6F),
    "grid_settings_read": (0x8ECC7C, 0x8ECE6E),
    "mapping_grid_transform": (0x8ECE6E, 0x8ED129),
    "mapping_grid_to_space": (0x8CC51C, 0x8CC5DE),
    "mapping_none_argument": (0xFA520, 0xFA54B),
    "mapping_identity_default": (0xF9D3C, 0xF9D7B),
    "mapping_constructor_call": (0xF9EEF, 0xF9F0A),
    "border_set_expands_padding": (0x3AE2CC, 0x3AE32D),
    "border_set_validates_and_stores": (0x8CBEE0, 0x8CC129),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require_hash(data, expected, label):
    if sha(data) != expected:
        raise ValueError(f"{label} source drift: this native proof applies only to the audited 15.9 client")


class NativeEvidence:
    def __init__(self, data):
        require_hash(data, EXE_HASH, "Executable")
        self.data = data
        self.pe = pefile.PE(data=data, fast_load=True)
        if self.pe.OPTIONAL_HEADER.ImageBase != BASE:
            raise ValueError("Unexpected PE image base")
        self.decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
        self.decoder.detail = True

    def read(self, rva, size):
        offset = self.pe.get_offset_from_rva(rva)
        value = self.data[offset:offset + size]
        if len(value) != size:
            raise ValueError("Truncated PE evidence range")
        return value

    def instructions(self, start, end):
        raw = self.read(start, end - start)
        items = []
        for instruction in self.decoder.disasm(raw, BASE + start):
            item = {"rva": hex(instruction.address - BASE), "mnemonic": instruction.mnemonic,
                    "operands": instruction.op_str, "bytes_hex": instruction.bytes.hex()}
            refs = []
            for operand in instruction.operands:
                if operand.type == capstone.x86.X86_OP_MEM and operand.mem.base == capstone.x86.X86_REG_RIP:
                    refs.append(hex(instruction.address + instruction.size + operand.mem.disp - BASE))
            if refs:
                item["rip_references_rva"] = refs
            items.append(item)
        if sum(len(bytes.fromhex(item["bytes_hex"])) for item in items) != len(raw):
            raise ValueError(f"Incomplete native disassembly at RVA {start:x}")
        return {"start_rva": hex(start), "end_rva": hex(end), "sha256": sha(raw), "instructions": items}

    def expect(self, rva, mnemonic, operands):
        instruction = next(self.decoder.disasm(self.read(rva, 16), BASE + rva))
        if (instruction.mnemonic, instruction.op_str) != (mnemonic, operands):
            raise ValueError(f"Native proof anchor changed at RVA {rva:x}")


def verify_native(data):
    native = NativeEvidence(data)
    checks = (
        (0x3AA7D4, "movss", "xmm6, dword ptr [rcx + 0x90]"),
        (0x3AA7E1, "addss", "xmm6, xmm6"),
        (0x3AA8C0, "movss", "xmm0, dword ptr [rcx + 0x90]"),
        (0x3AA8D4, "cvtsi2ss", "xmm4, dword ptr [rcx + 0x94]"),
        (0x3AA8E9, "cvtsi2ss", "xmm3, dword ptr [rcx + 0x98]"),
        (0x3AA8DC, "inc", "eax"), (0x3AA906, "inc", "eax"),
        (0x3AA914, "addss", "xmm4, xmm8"), (0x3AA921, "subss", "xmm1, xmm8"),
        (0x3AA92E, "subss", "xmm2, xmm7"), (0x3AA932, "addss", "xmm3, xmm7"),
        (0x3ADF7A, "call", "0x1403aa840"),
        (0x3AE018, "lea", "rdx, [rsp + 0x3c]"),
        (0x3AE022, "lea", "rdx, [rsp + 0x30]"),
        (0x3AE027, "mov", "qword ptr [rbx + 0x18], rax"),
        (0x3AE030, "mov", "qword ptr [rbx + 0x20], rax"),
        (0x3AD49D, "lea", "rdx, [rsp + 0x2c]"),
        (0x3AD4A7, "lea", "rdx, [rsp + 0x20]"),
        (0x8ECC48, "movss", "dword ptr [rax + 0x90], xmm6"),
        (0x8CC543, "mov", "dword ptr [rbx + 0x98], ecx"),
        (0x8CC551, "mov", "dword ptr [rbx + 0x94], edx"),
        (0x8CC56D, "mov", "dword ptr [rbx + 0x9c], eax"),
        (0x8CC575, "mov", "dword ptr [rbx + 0xa0], ecx"),
        (0x3AE2CC, "movss", "xmm0, dword ptr [rbx + 0x90]"),
        (0x3AE2D4, "addss", "xmm0, xmm0"),
        (0x3AE328, "call", "0x1408cbee0"),
        (0x8CC043, "movups", "xmmword ptr [rdi + 0xa4], xmm0"),
        (0x8CC04F, "movsd", "qword ptr [rdi + 0xb4], xmm1"),
        (0x3AD324, "movups", "xmm4, xmmword ptr [rcx + 0xa4]"),
    )
    for item in checks:
        native.expect(*item)
    if struct.unpack("<f", native.read(0x2582974, 4))[0] != 100.0:
        raise ValueError("Default chunk size literal changed")
    identity = list(struct.unpack("<16f", native.read(0x2448400, 64)))
    if identity != [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]:
        raise ValueError("Default geometry matrix is not identity")
    strings = {}
    for rva, text in ((0x24C3C70, "chunkSize"), (0x24C3CB0, "bounds/minX"), (0x24C3CA0, "bounds/minY"), (0x24C3C90, "bounds/maxX"), (0x24C3C80, "bounds/maxY")):
        if native.read(rva, len(text) + 1) != text.encode() + b"\0":
            raise ValueError("Native settings field name changed")
        strings[hex(rva)] = text
    return {"ranges": {name: native.instructions(*limits) for name, limits in NATIVE_RANGES.items()},
            "field_names": strings, "default_chunk_size": {"rva": "0x2582974", "value": 100.0},
            "default_mapping_matrix": {"rva": "0x2448400", "values": identity},
            "tuple_layout": {"C_box": "min_vector followed by max_vector", "Python_tuple": "max_vector, min_vector"}}


def bytecode_trace(code):
    pending, visited, items = [0], set(), []
    while pending:
        pc = pending.pop()
        while pc not in visited:
            visited.add(pc)
            item = instruction_at(code, pc)
            op, arg, pc = item["opcode"], item["argument"], item["next"]
            if op in {"LOAD_GLOBAL", "LOAD_NAME", "LOAD_ATTR", "STORE_ATTR", "STORE_NAME", "IMPORT_NAME", "IMPORT_FROM"}:
                item["symbol"] = code.co_names[arg]
            elif op in {"LOAD_FAST", "STORE_FAST"}:
                item["symbol"] = code.co_varnames[arg]
            elif op == "LOAD_CONST":
                item["constant"] = json_value(code.co_consts[arg])
            items.append(item)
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
    return sorted(items, key=lambda item: item["offset"])


def original_bounds_from_settings(payload, default_chunk=100.0, padding_chunks=2.0):
    root = ET.fromstring(payload)
    bounds = root.find("bounds")
    if bounds is None:
        raise ValueError("Map has no grid bounds")
    values = {}
    for key in ("minX", "maxX", "minY", "maxY"):
        raw = bounds.attrib.get(key, bounds.findtext(key))
        if raw is None:
            raise ValueError(f"Missing {key}")
        values[key] = int(raw)
    explicit = root.findtext("chunkSize")
    chunk = float(explicit) if explicit is not None else default_chunk
    if not 0 < chunk < 1e6:
        raise ValueError("Invalid chunk size")
    result = {"min_x": (values["minX"] + padding_chunks) * chunk,
              "max_x": (values["maxX"] + 1 - padding_chunks) * chunk,
              "min_z": (values["minY"] + padding_chunks) * chunk,
              "max_z": (values["maxY"] + 1 - padding_chunks) * chunk}
    if result["max_x"] <= result["min_x"] or result["max_z"] <= result["min_z"]:
        raise ValueError("Map is too small after the verified native border inset")
    return result, {"grid_bounds": values, "chunk_size_engine": chunk,
                    "chunk_size_source": "space.settings/chunkSize" if explicit is not None else "native_default_RVA_0x2582974",
                    "inset_per_side_chunks": padding_chunks, "inset_per_side_engine": padding_chunks * chunk,
                    "maximum_grid_bound_is_inclusive": True}


def png_dimensions(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Invalid PNG")
    return list(struct.unpack(">II", data[16:24]))


def verify_gui(data):
    text = data.decode("utf-8")
    required = (
        'minimapEntity.mapBorder.ratio', '- scaleRatio * minimapEntity.mapBorder.relativeMargin.x',
        '- scaleRatio * minimapEntity.mapBorder.relativeMargin.y',
        '(bind backgroundImage "\'url:\' + mapEntity.mapInfo.minimapWaterPath")',
        '(bind backgroundImage "\'url:\' + mapEntity.mapInfo.minimapPath")',
        '(bind width "scaleRatio * mapBorderScale")', '(bind height "scaleRatio * mapBorderScale")',
        '(bind left "mapBorderMarginX * mapBorderScale")', '(bind top "mapBorderMarginY * mapBorderScale")',
    )
    if any(fragment not in text for fragment in required):
        raise ValueError("Minimap GUI binding changed")
    return [{"line": index + 1, "text": line} for index, line in enumerate(text.splitlines()) if 290 <= index <= 380]


def extract(game_root: Path, manifest_path: Path, output: Path, docs: Path | None = None):
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    if manifest.get("build") != "13357625" or manifest.get("status") != "complete":
        raise ValueError("A complete target-build resource manifest is required")
    exe = game_root / "bin/13357625/bin64/WorldOfWarships64.exe"
    archive = game_root / "bin/13357625/res/scripts.zip"
    exe_bytes, archive_bytes = exe.read_bytes(), archive.read_bytes()
    require_hash(archive_bytes, ZIP_HASH, "scripts.zip")
    if manifest["scripts_zip_audit"]["sha256"] != ZIP_HASH:
        raise ValueError("Resource archive hash mismatch")
    if output.resolve().is_relative_to(game_root.resolve()):
        raise ValueError("Output must be outside the game installation")
    native = verify_native(exe_bytes)
    python_sources = []
    with ZipFile(archive) as source_zip:
        for member in PYTHON_MEMBERS:
            data = source_zip.read(member)
            module, decryption = decrypt_pyc(data)
            proof = []
            for code_path, code in walk_code(module):
                if (member.endswith("Junk.pyc") and (code_path == "module" or {"freeSpaceX", "freeSpaceY"}.issubset(code.co_varnames))) or \
                   ("SpaceSizeUtils" in module.co_names and any(name in code.co_names for name in ("getMapBorder", "_SpaceSizeUtils__spaceX"))) or \
                   ("relativeMargin" in code.co_names) or ("addSpaceGeometryMapping" in code.co_names and code_path != "module"):
                    proof.append({"code_path": code_path, "symbols": list(code.co_names), "trace": bytecode_trace(code)})
            python_sources.append({"member": member, "sha256": sha(data), "decryption": decryption, "proof": proof})
    vfs = PinnedResources(game_root, "13357625")
    gui, gui_source = vfs.read(GUI_PATH)
    gui_lines = verify_gui(gui)
    maps = {}
    for item in manifest["maps"]:
        map_id = item["map_id"]
        by_kind = {}
        for category, filename in (("map_settings", "space.settings"), ("map_minimap", "minimap.png"), ("map_water", "minimap_water.png")):
            matches = [record for record in manifest["resources"] if record["category"] == category and record["source"]["virtual_path"] == f"spaces/{map_id}/{filename}"]
            if len(matches) != 1:
                raise ValueError(f"Expected one verified {filename} for {map_id}")
            record = matches[0]
            data = Path(record["output_path"]).read_bytes()
            if sha(data) != record["sha256"]:
                raise ValueError(f"Resource drift: {map_id}/{filename}")
            by_kind[category] = (record, data)
        bounds, derivation = original_bounds_from_settings(by_kind["map_settings"][1])
        dimensions = png_dimensions(by_kind["map_minimap"][1])
        water_dimensions = png_dimensions(by_kind["map_water"][1])
        if dimensions != water_dimensions or dimensions[0] != dimensions[1] or bounds["max_x"] - bounds["min_x"] != bounds["max_z"] - bounds["min_z"]:
            raise ValueError("Non-square or mismatched map layers require separate GUI validation")
        maps[map_id] = {"status": "statically_verified_standard_mapping", "original_bounds_engine": bounds,
                        "minimap_dimensions_pixels": dimensions, "water_dimensions_pixels": water_dimensions,
                        "derivation": derivation,
                        "source_hashes": {kind: record["sha256"] for kind, (record, _) in by_kind.items()},
                        "source_paths": {kind: record["output_path"] for kind, (record, _) in by_kind.items()},
                        "native_identity_mapping_scope": True, "manual_visual_validation": False}
    profile = {
        "schema_version": 1, "client_version": VERSION, "build": "13357625",
        "status": "statically_verified_background_mapping", "game_execution": False,
        "source_executable": str(exe.resolve()), "source_executable_sha256": sha(exe_bytes), "exe_sha256": sha(exe_bytes),
        "source_archive": str(archive.resolve()), "source_archive_sha256": sha(archive_bytes),
        "resource_manifest": str(manifest_path.resolve()), "resource_manifest_sha256": sha(manifest_bytes),
        "native_tuple_order": "max_min", "mapping_scope": "single_identity_mapping",
        "verified": {"native_original_bounds": True, "native_chunk_default": True, "native_tuple_order": True,
                     "png_consumer_transform": True, "native_set_read_padding_cancels": True, "manual_visual_validation": False,
                     "arbitrary_geometry_transforms": False, "runtime_space_mapping_matrix": False},
        "projection": {"u": "(x-original_min_x)/(original_max_x-original_min_x)",
                       "v": "(original_max_z-z)/(original_max_z-original_min_z)", "positive_x": "right", "positive_z": "up",
                       "pixel_convention": "continuous_edges_0_to_width_and_0_to_height", "clamp": False,
                       "rotation": "unrotated source PNG; dynamic GUI camera rotation is excluded"},
        "layers": {"land": "minimap.png", "water": "minimap_water.png", "land_sizing": "cover; square source and square extent",
                   "water_sizing": "fill playable viewport", "compositing": "preserve source alpha; land over water",
                   "warning": "Do not treat RGB values of fully transparent pixels as visible land or obstacles."},
        "maps": maps, "native_evidence": native, "python_sources": python_sources,
        "gui_source": {**gui_source, "sha256": sha(gui), "lines": gui_lines},
        "limitations": ["This profile applies to the standard single identity geometry mapping path; transformed or additional geometry mappings require independent validation.",
                        "Static source proof is not a claim of manual screenshot validation or landmark-based image registration.",
                        "The original land PNG extent is independent of the current playable border; zoom/cropping uses the actual configured border.",
                        "MapBorderDef returns min,max, while native Lesta wrappers return max,min. The previous negative-x convention conflated these orders."],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if docs is not None:
        docs.parent.mkdir(parents=True, exist_ok=True)
        rows = "\n".join(f"| {name} | {record['derivation']['chunk_size_engine']:g} | {record['original_bounds_engine']['min_x']:g}..{record['original_bounds_engine']['max_x']:g} | {record['original_bounds_engine']['min_z']:g}..{record['original_bounds_engine']['max_z']:g} |" for name, record in maps.items())
        docs.write_text(f"""# P0 底图贴合证据

目标固定 `{VERSION}`；未启动、注入、修改或执行游戏代码。证据来自本机 EXE 静态指令、解封装后的 Python 2.7 代码对象、Unbound GUI 和已验证地图资源。完整偏移、反汇编、字节哈希保存在 `artifacts/p0/background_schema.json`。EXE SHA256 为 `{EXE_HASH}`。

## 原生坐标链与关键纠错

1. `Lesta.getOriginalMapBorder` 注册函数 RVA `0x31340` 指向 Python wrapper `0x3ada30`。wrapper 调用 helper `0x3aa840`，后者读取 space 的 `chunkSize +0x90` 和四个格网边界 `+0x94/+0x98/+0x9c/+0xa0`。
2. helper 计算 `min*chunk+padding` 与 `(max+1)*chunk-padding`；最大格网索引包含在范围内。`getChunkFreeSpace` 的 RVA `0x3aa7d4/0x3aa7e1` 直接返回 `2*chunkSize`。
3. `Junk.getOriginalMapBorder` 的默认参数均为 0.0，`checkOffset` 因而传入两格 padding。`chunkSize` 缺失时，设置读取函数 RVA `0x8ecc1f` 使用地址 RVA `0x2582974` 的 float32 `100.0`；这次默认值来自已审阅原生指令，而非沿用旧经验。
4. `space.settings` 格网字段先进入 mapping，再由 RVA `0x8cc537..0x8cc575` 复制到 space。标准 `SpaceLoader` 调 `addSpaceGeometryMapping(space,None,mapId)`；native None 路径使用 RVA `0x2448400` 的 4×4 单位矩阵。本工具只覆盖这条单个、未旋转 mapping 路径。
5. **native tuple 的实际顺序为 max,min。** helper 内存中的框为 min,max，但 wrapper 在 RVA `0x3ae018..0x3ae030` 先把 max 放入 Python tuple[0]，再放 min。`getMapBorder` wrapper 同样如此。`MapBorderDef` 自己返回 min,max，不能把两种接口混为一谈。

因此 `SpaceSizeUtils` 真实归一化为：

```text
u = (x - original_min_x) / original_width
v = (original_max_z - z) / original_height
PNG_x = u * PNG_width
PNG_y = v * PNG_height
```

正 x 向右、正 z 向上。连续边缘坐标为 0..width、0..height，不把 width 当作最后一个像素索引；超界结果保留，不夹取。

## 原始 PNG 范围

| 地图 | chunk 引擎单位 | x 范围 | z 范围 |
|---|---:|---:|---:|
{rows}

范围保留实际 min/max，不强行以零点居中。本 profile 共 {len(profile['maps'])} 张图，陆地图与水层的像素尺寸逐图记录；地图坐标仍为引擎单位，本文件不推导米。

## 原始底图与可玩裁剪分离

`Lesta.setMapBorder` RVA `0x3ae2cc..0x3ae328` 先将有效配置框每边外扩两格；setter 验证位于完整原始格网内后存储，`getMapBorder` 再减去相同两格，因此有效且包含于原始可玩范围的配置框能逐值还原。越界设置会被拒绝，工具也拒绝，不能自行夹取。

`MinimapSystem` 将原始宽/可玩宽写入 `ratio`，将起点差/原始宽写入 `relativeMargin`。`minimap.unbound` 第 295–297、371–379 行随后设置陆地图层的尺寸、left/top：

```text
land_size = viewport_size * ratio
land_offset = -viewport_size * relativeMargin * ratio
```

将可玩坐标代入该 GUI 变换，比例和起点差抵消，恰得上面的原始 PNG 归一化式。可玩框缩小时应裁剪/缩放原图，而不是把整张原图重新拉伸到缩小框。

## 透明度和验证范围

GUI 第 348–356 行先绘制水层 `minimap_water.png`；第 371–379 行再绘制带 alpha 的陆地图 `minimap.png`。必须保留 alpha 合成；透明像素里的隐藏 RGB 不代表陆地。工具不生成或修改地图图像。

这里完成的是目标客户端源数据与指令链的静态验证，没有声称完成玩家截图人工核对、岛屿地标配准或回放内 mapping 矩阵逐包核对。任意旋转、平移、多 mapping 和动态旋转小地图不属于此 profile；调用方应核实使用标准 mapping 路径。

## 接口

`load_background_schema(path)`、`background_bounds(schema,map_id)`、`world_to_png(x,z,schema,map_id)`、`png_to_world(px,py,schema,map_id)`、`viewport_from_configured_bounds(schema,map_id,bounds)`、`png_crop_for_viewport(...)`、`gui_background_transform(...)`。
""", encoding="utf-8")
    return profile


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-root", type=Path, required=True)
    parser.add_argument("--resource-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--docs", type=Path)
    args = parser.parse_args(argv)
    result = extract(args.game_root, args.resource_manifest, args.output, args.docs)
    print(json.dumps({"status": result["status"], "maps": len(result["maps"]), "native_tuple_order": result["native_tuple_order"], "default_chunk_size": 100, "inset_chunks_per_side": 2}))


if __name__ == "__main__":
    main()

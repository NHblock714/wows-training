"""Write the Tier X in-game plate and fitted projectile coverage ledger."""
import argparse
from collections import Counter
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'src/wows_training'
REPORT = ROOT / 'docs/舰历对决装甲与炮弹覆盖.md'
ZONES = ('bow', 'midsection', 'side', 'superstructure', 'citadel')
CLASSES = {'BB': '战列', 'CA': '巡洋', 'DD': '驱逐', 'CV': '航母', 'SS': '潜艇'}


def table(stem):
    return json.loads((PACKAGE / f'duel_{stem}_metadata.json').read_bytes())


def plate_cell(row, zone):
    status = row['zone_status'][zone]
    if status == 'not_applicable':
        return '无核心区'
    if status == 'no_native_compartment':
        return '无独立部件'
    plate = row['plates'].get(zone)
    if plate is None:
        return '待核'
    return f"{plate['mm']:g}" + ('†' if status == 'gameparams_named_section' else '')


def ammo_cell(kind, ammo):
    if not ammo:
        return '—'
    if kind == 'HE':
        return f"{ammo['penetration_mm']:g}"
    angles = f"{ammo['ricochet_start_deg']:g}°/{ammo['ricochet_always_deg']:g}°"
    if kind == 'SAP':
        return f"{ammo['penetration_mm']:g} · {angles}"
    curve = ammo['penetration_curve_mm']
    return f'{angles} · {len(curve)}点/{curve[-1][0]:g} km'


def report():
    armor = table('armor')
    shells = table('shell')['ships']
    modes = table('weapon_mode')['ships']
    roster = sorted(table('hull').values(), key=lambda ship: (ship['ship_class'], ship['ship_index']))
    ships = armor['ships']
    if {ship['ship_id'] for ship in roster} != ships.keys() or ships.keys() != shells.keys():
        raise ValueError('Hull, shell and armor rosters differ')
    status_counts = Counter(row['status'] for row in shells.values())
    lines = [
        '# 舰历对决装甲与炮弹覆盖', '',
        f"数据来自 WoWS 亚服客户端构建 {armor['version']}。下表逐项列出牌池内全部 {len(ships)} 个 X 级舰船 ID。"
        '按原生国家分类排除 Events 活动专属舰。常规舰的黑色、金色及联动版本保留各自的装甲、武器与实装弹。表中厚度和固定穿深的单位为毫米。', '',
        f"原装主炮已核验 {status_counts['verified']} 艘，原舰未配备主炮 {status_counts['not_fitted']} 艘，"
        f"炮组资料待核 {status_counts['unavailable']} 艘。每行以原装炮组为准，替代模式见附表。"
        'AP 列给出起跳角、必跳角、曲线采样数和最大采样距离。HE 与 SAP 列给出本弹固定穿深。', '',
        '装甲取本舰命名部件的一块代表板。† 表示直接取自本舰 GameParams 命名材料及其首个有效配置层。'
        '这类数值有原始材质与厚度记录，不能据此确认某块板在缺失的碰撞网格上所占的面积或准确高度。'
        '未标 † 的厚度有客户端碰撞几何佐证。无独立部件表示该舰既无对应命名装甲板，也没有单独的该部位配置。', '',
        '[逐舰装甲和弹药原始记录](../src/wows_training/duel_armor_metadata.json) · '
        '[原装炮组](../src/wows_training/duel_shell_metadata.json) · '
        '[替代模式](../src/wows_training/duel_weapon_mode_metadata.json)', '',
        '| 舰船 | 舰级／客户端编号／舰船 ID | 艏 | 中段 | 侧舷 | 上层 | 核心 | HE | AP | SAP |',
        '| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |',
    ]
    for ship in roster:
        ship_id = ship['ship_id']
        row = ships[ship_id]
        identifiers = f"{CLASSES[ship['ship_class']]} · {ship['ship_index']} · {ship_id}"
        cells = [ship['name'], identifiers, *(plate_cell(row, zone) for zone in ZONES)]
        if shells[ship_id]['status'] == 'verified':
            cells.extend(ammo_cell(kind, row['ammo'].get(kind)) for kind in ('HE', 'AP', 'SAP'))
        else:
            cells.extend(['无原装主炮' if shells[ship_id]['status'] == 'not_fitted' else '炮组待核', '—', '—'])
        lines.append('| ' + ' | '.join(cells) + ' |')
    lines += ['', '## 替代模式实装弹', '', '| 舰船 | 舰船 ID | 弹种 | 炮弹编号 | 穿深或跳弹角与曲线 |', '| --- | --- | --- | --- | --- |']
    for ship in roster:
        ship_id = ship['ship_id']
        for kind, choices in modes.get(ship_id, {}).get('alternate_ammo', {}).items():
            for ammo in choices:
                lines.append(f"| {ship['name']} | {ship_id} | {kind} | {ammo['id']} | {ammo_cell(kind, ammo)} |")
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    content = report()
    if args.check:
        if not REPORT.is_file() or REPORT.read_text(encoding='utf8') != content:
            raise SystemExit('Armor coverage report is out of date')
    else:
        REPORT.write_text(content, encoding='utf8')

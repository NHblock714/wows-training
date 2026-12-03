"""Write the reviewable Chinese Tier X card catalog from the live duel engine data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from wows_training.duel_engine import catalog
from wows_training.duel_fleet_catalog import HULLS


CLASS_NAMES = {'DD':'驱逐舰', 'CA':'巡洋舰', 'BB':'战列舰', 'CV':'航空母舰', 'SS':'潜艇'}
GROUP_NAMES = {
    'upgradeable':'科技树', 'ultimate':'特殊', 'disabled':'停用记录', 'clan':'军团版本',
    'earlyAccess':'抢先体验', 'preserved':'保留记录', 'unavailable':'不可用记录',
    'experimental':'实验', 'coopOnly':'合作模式', 'demoWithoutStats':'展示',
    'demoWithoutStatsPrem':'特殊展示',
}
PLANE_EQUIPMENT = {
    'planeTacticalFighters':'巡逻战斗机', 'planeSmokeGenerator':'机载烟幕发生器',
    'activeManeuvering':'规避机动', 'tacticalFireExtinguishing':'空中灭火支援',
    'tacticalBuffHeal':'空中维修支援', 'healForsage':'引擎冷却',
}


def _airwing_appendix():
    native = json.loads((ROOT/'src/wows_training/duel_squadron_metadata.json').read_text('utf8'))['ships']
    carriers = sorted((r for r in HULLS.values() if r['ship_class']=='CV'),key=lambda r:(r['nation'],r['name']))
    lines=['## 航空母舰的原生中队和机载槽位', '',
           '下列为本机亚服 GameParams 原始模块。秒数是原版动作时间和冷却时间；演习费用、回合冷却和次数见舰卡。'
           '同槽的可选消耗品以“或”相连。演习选用的中队用粗体机名标出。'
           '[逐机原始资料](../src/wows_training/duel_squadron_metadata.json)', '']
    for ship in carriers:
        lines += [f"### {ship['name']}（{ship['ship_index']}）", '',
                  '| 机种 | 飞机 | 模块 | 机载消耗品（作用 / 冷却 / 次数） |',
                  '| --- | --- | --- | --- |']
        for plane in native[ship['ship_id']]:
            slots=[]
            for sl in plane['slots']:
                options=[]
                for a in sl['choices']:
                    name=PLANE_EQUIPMENT.get(a['type'], a['type'] or a['id'])
                    timing=[f'{a[k]:g}秒' if isinstance(a.get(k),(float,int)) else '未知'
                            for k in ('seconds','cooldown')]
                    shots=a.get('charges')
                    timing.append('不限次' if shots==-1 else f'{shots}次' if isinstance(shots,int) else '未知')
                    options.append(name+'（'+'/'.join(timing)+'）')
                if options:
                    slots.append('槽'+str(sl['slot']+1)+' '+' 或 '.join(options))
            name=str(plane['name'] or plane['index']).replace('|','\\|')
            if plane['selected']:
                name='**'+name+'**'
            equipment=' / '.join(slots) or '原版数据无机载槽'
            lines.append(f"| {plane['type_label']} | {name} · `{plane['index']}` | `{plane['module']}` | {equipment} |")
        lines.append('')
    return lines


def report():
    cards = {c['key']: c for c in catalog() if c['kind'] == 'ship'}
    native_hulls = json.loads((ROOT/'src/wows_training/duel_hull_metadata.json').read_text('utf8'))
    metadata = ROOT/'src/wows_training/duel_shell_metadata.json'
    version = json.loads(metadata.read_text('utf8'))['version']
    counts = Counter(row['ship_class'] for row in HULLS.values())
    originals = sum(key == r['base_key'] for key,r in HULLS.items())
    encyclopedia = sum(r['source_status']=='public_encyclopedia' for r in HULLS.values())
    lines = ['# 舰历对决｜X 级逐舰卡册', '',
             f'本册共收录本机客户端 {version} 的 **{len(HULLS)} 个 X 级舰船 ID**。方括号租借舰已排除。'
             f'其中 {encyclopedia} 个亦见于项目的公开百科快照，{len(HULLS)-encyclopedia} 个仅见于客户端名录。'
             f'卡池含 {originals} 套独立设计，另有 {len(HULLS)-originals} 个独立舰船 ID 采用原舰规则。',
             '', '火力以普通主炮所有已装炮位为理论上限。每个弹种分别汇总「炮管数 × 单发伤害 × 60 ÷ 原装装填秒数」，取最高 DPM 除以 80,000 后四舍五入。有炮的白档为 1～8 点。'
             '标准齐射基值为白档火力乘原装装填格数（20 秒一格，向上取整），再加一次舰历和本回合的火力修正。原舰每分钟伤害不计命中率、装甲、火灾、角度或消耗品加成。'
             '无常规主炮的舰卡不能炮击或还击，舰历火力加成用于实际配备的航空主目标、单路鱼雷、副炮或反潜攻击。', '', '数值列为「部署指挥 / 白档火力 / 白档耐久 / 舰载防空」。防空采用原舰装配换算，未知值标为待核。专属技每张舰卡可发动一次，括号内是发动所需指挥。'
             '原舰列记录同版客户端的最大适配舰体耐久和可装主炮模块，演习列用于对战。'
             '来源列记录本地资料收录状态和客户端内部分类。'
             '同一玩家同一舰船 ID 每个己方回合最多部署一次，已核对的不同版本可独立部署。', '',
             '航母资料按舰体、机种与所属机载消耗品阅读。浩舰公开资料页提供 WG 正式服与公测服的版本选择，'
             '并列出攻击机、轰炸机、鱼雷机、跳弹轰炸机和水雷轰炸机分类。'
             '以埃塞克斯为例，火箭攻击机和俯冲轰炸机中队可布设烟幕，舰体的损管与战斗机属于舰体槽位。'
             '[浩舰数据库](https://iwarship.net/wowsdb/index) · '
             '[WG 官方美航指南](https://worldofwarships.com/en/news_ingame/news/game-guides/how-to-play-new-us-aircraft-carriers)',
             '', '编成和联机交互见 [制作规格](舰历对决制作规格.md)。', '']
    for cl,title in CLASS_NAMES.items():
        lines.extend([f'## {title}（{counts[cl]}）', '',
                      '| 舰名 | 来源／版本 | 客户端索引／舰船 ID | 原舰耐久与主炮 | 费／攻／耐／防空 | 常规舰装 | 专属技与使用方式 |',
                      '| --- | --- | --- | --- | --- | --- | --- |'])
        ordered = sorted((r for r in HULLS.values() if r['ship_class']==cl),
                         key=lambda r:(r['nation'], HULLS[r['base_key']]['name'], r['key']!=r['base_key'],r['ship_index']))
        for r in ordered:
            key,base=r['key'],r['base_key']
            card=cards[key]
            canonical=HULLS[base]
            source='公开百科' if r['source_status']=='public_encyclopedia' else '客户端专属'
            group=GROUP_NAMES.get(r['client_group'],r['client_group'])
            edition=f"{r['edition']} · 继承{canonical['name']}" if key!=base else '独立设计'
            acts=[a for a in card['abilities'] if a['key']!='signature']
            hull_acts=[a['name'] for a in acts if a.get('scope')!='squadron']
            groups=[]
            for squadron in card.get('squadrons', ()):
                labels=[a['name'] for a in acts if a.get('scope')=='squadron' and a.get('squadron')==squadron['key']]
                groups.append(squadron['name']+'（'+'、'.join(labels)+'）' if labels else squadron['name'])
            ordinary='、'.join(hull_acts) or '仅专属技'
            if groups:
                ordinary='舰体 '+ordinary+'<br>中队 '+'<br>'.join(groups)
            traits=[t['name'] for t in card['traits'] if t['key']!='signature']
            if traits:
                ordinary+=' · '+'、'.join(traits)
            if base in ('reef','cape','squall','shoal','meridian','citadel'):
                ordinary+='。'+card['text']
            s=r['signature']
            effect=s['text'].removeprefix('每张舰卡一次。')
            native = native_hulls[r['ship_index']]
            reference = f"{native['hp_native']:,.0f} HP"
            guns = native['main_gun_options']
            if guns:
                reference += '<br>' + '、'.join(f'{mm} mm／{reload:g} 秒' for mm, reload in guns)
            battery = card['combat_profile']['batteries']
            if battery:
                reference += '<br>' + '；'.join(f'{kind} {row["barrels"]} 管／齐射 {row["salvo_alpha"]:,.0f}／DPM {row["dpm"]:,.0f}'
                                                for kind, row in battery.items())
            else:
                reference += '<br>' + ('未装主炮' if card['combat_profile']['main_gun_status'] == 'not_fitted'
                                      else '特殊武器炮位待核，未开放主炮')
            cols=[r['name'],f'{source} · {group} · {edition}',f"`{r['ship_index']}` / `{r['ship_id']}`",
                  reference, f"{card['cost']} / {card['attack']} / {card['max_hp']} / {card['aa'] if card['aa'] is not None else '待核'}",ordinary,
                  f"**{s['name']}**（{s['cost']}）{effect}"]
            lines.append('| '+' | '.join(value.replace('|','\\|') for value in cols)+' |')
        lines.append('')
    return '\n'.join(lines + _airwing_appendix())


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'docs/舰历对决逐舰卡册.md')
    parser.add_argument('--check',action='store_true',help='Verify that the existing version matches the registry')
    args=parser.parse_args()
    text=report()
    if args.check:
        if args.output.read_text('utf8')!=text:
            raise SystemExit('Card catalog is out of date.')
    else:
        args.output.write_text(text,'utf8')
    print(f'{len(HULLS)} ship IDs: {args.output}')

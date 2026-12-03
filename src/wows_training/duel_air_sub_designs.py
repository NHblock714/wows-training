"""Authored duel signatures for aircraft carriers and submarines, indexed by native hull.

These are game rules for the card table. A verified cosmetic edition inherits
its parent's rule in the fleet catalog; distinct historic and event hulls can
have separate play patterns.
"""

# title, visible board prerequisite, effect, magnitude, command cost
SIGNATURES = {
    # Fleet aviation: deck cycles, interception and diversion are separate decisions.
    'PRSA990': ('全队出击', 'formation', 'strike', 3, 3),
    'PGSA990': ('后勤整备', 'rear', 'resupply', 1, 2),
    'PJSA910': ('应急整备', 'wounded', 'resupply', 1, 1),
    'PVSA710': ('旗舰补给', 'alone', 'supply', 3, 2),
    'PJSA710': ('云开雾散', 'hidden', 'reveal', 2, 2),
    'PBSA710': ('海上明灯', 'outnumbered', 'mend', 3, 1),
    'PGSA610': ('跳弹突防', 'screen', 'flank', 2, 2),
    'PGSA510': ('空袭护舰', 'spent', 'strip', 1, 1),
    'PBSA510': ('密集投弹', 'formation', 'strip', 2, 2),
    'PASA510': ('重云压顶', 'rear', 'strike', 3, 3),
    'PBSA210': ('如影随形', 'fresh', 'disrupt', 1, 2),
    'PASA910': ('甲板整备', 'always', 'resupply', 1, 2),
    'PRSA110': ('一击脱离', 'alone', 'strike', 3, 2),
    'PJSA110': ('交叉投雷', 'exposed', 'ambush', 1, 1),
    'PGSA110': ('穿甲空袭', 'screen', 'strip', 3, 3),
    'PASA110': ('后勤调度', 'rear', 'salvage', 1, 1),
    'PASA020': ('空投烟幕', 'air_smoke', 'veil', 1, 1),
    'PJSA017': ('甲板补给', 'vanguard', 'resupply', 1, 1),
    'PASA015': ('物资调配', 'reserve', 'salvage', 1, 1),
    'PXSA010': ('航迹判读', 'fresh', 'reveal', 1, 1),
    # Undersea platforms: different payoffs for concealment, surfacing and screening.
    'PRSS999': ('听音警戒', 'fresh', 'screening', 1, 1),
    'PBSS910': ('施放烟幕', 'reserve', 'veil', 1, 1),
    'PJSS720': ('甲板炮击', 'spent', 'strike', 2, 1),
    'PWSS710': ('浮航强攻', 'exposed', 'boost', 1, 1),
    'PHSS710': ('浅滩伏击', 'vanguard', 'ambush', 1, 1),
    'PFSS710': ('浮航炮击', 'fresh', 'strike', 2, 2),
    'PBSS710': ('雾中听声', 'hidden', 'reveal', 1, 1),
    'PASS710': ('回身一箭', 'wounded', 'strike', 2, 1),
    'PGSS510': ('金蝉脱壳', 'wounded', 'veil', 1, 1),
    'PASS510': ('无声抵近', 'exposed', 'flank', 2, 2),
    'PXSS507': ('暗礁伏击', 'outnumbered', 'ambush', 1, 1),
    'PGSS210': ('水下补给', 'rear', 'resupply', 1, 1),
    'PASS210': ('艏艉轮射', 'spent', 'flank', 1, 1),
    'PXSS207': ('水声干扰', 'formation', 'disrupt', 1, 2),
    'PRSS110': ('前卫急袭', 'vanguard', 'flank', 1, 1),
    'PISS110': ('侧翼破阵', 'screen', 'strip', 2, 2),
    'PGSS110': ('艇载备件', 'alone', 'resupply', 1, 2),
    'PBSS110': ('长航值更', 'alone', 'salvage', 1, 1),
    'PASS110': ('借烟整备', 'hidden', 'resupply', 1, 1),
}

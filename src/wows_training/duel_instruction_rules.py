"""Card-scale translations of the fitted ASIA 15.10.0.13533378 RageMode records."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Instruction:
    name: str
    text: str
    maximum: int
    effect: str
    gains: tuple[tuple[str, int], ...]
    automatic: bool = False
    idle_decay: int = 1

    def gain(self, trigger):
        return next((value for key, value in self.gains if key == trigger), 0)


_MAIN = (('main', 1),)
_WISCONSIN = Instruction('立即系统装填', '主动炮击命中敌舰增加 1 格。满 3 格按 F，使主炮立即就绪，已有舰装冷却缩短一回合。',
                         3, 'systems_reload', _MAIN)
_SIBIR = Instruction('立即主炮校准', '副炮命中增加 2 格，被敌舰实际炮击增加 1 格。满 4 格按 F，抵消本回合下一次主炮攻击的瞄准减伤。',
                     4, 'gunnery', (('secondary', 2), ('exposure', 1)))
_LIBERTAD = Instruction('改进型副炮弹药', '主动炮击命中增加 2 格，被敌舰实际炮击增加 1 格。满 4 格按 F，结束副炮冷却，本回合副炮可打远舰位且伤害增加 1。',
                        4, 'secondary_boost', (('main', 2), ('exposure', 1)))
_SUPPORT = Instruction('支援火控校准', '支援另一艘友舰增加 2 格，自用增加 1 格。满 4 格按 F，本回合下一次有效 AP 炮击增加 1 点火力并忽略瞄准减伤。',
                       4, 'ap_accuracy', (('support_ally', 2), ('support_self', 1)), idle_decay=0)


INSTRUCTIONS = {
    'PASB730': _WISCONSIN,
    'PASB940': _WISCONSIN,
    'PRSB710': _SIBIR,
    'PVSB010': _LIBERTAD,
    'PVSB990': _LIBERTAD,
    'PVSC110': Instruction('舰装作战准备', '主动炮击命中增加 1 格。满 3 格按 F，已有舰装冷却缩短一回合。',
                           3, 'consumables_reload', _MAIN),
    'PFSD820': Instruction('立即主炮装填', '主动炮击命中增加 1 格。满 3 格自动发动，使刚开火或装填中的主炮立即就绪。',
                           3, 'gun_reload', _MAIN, automatic=True),
    'PVSD010': Instruction('AP 弹增伤', '主动炮击命中增加 1 格。满 3 格后，在能主动炮击的己方回合自动待命，有效 AP 炮击增加 1 点火力。',
                           3, 'ap_damage', _MAIN, automatic=True),
    'PVSC710': Instruction('改进型穿甲炮弹', '主动炮击命中增加 1 格。满 4 格按 F，本回合 AP 穿深估算翻倍，有效炮击火力增加 1。副炮立即就绪，扩展到远舰位且伤害增加 1。',
                           4, 'ap_secondary', _MAIN),
    'PFSC720': Instruction('强化高爆副炮', '主动炮击命中增加 1 格。满 3 格按 F，副炮立即就绪，穿深由 21 提升到 33.6 毫米，并忽略规避造成的副炮减伤。',
                           3, 'he_secondary', _MAIN),
    'PVSB710': Instruction('命中后快速装填', '主炮穿透或过穿并造成伤害时增加 1 格，核心命中增加 3 格。满 4 格按 F，主炮就绪，已有舰装冷却缩短一回合。',
                           4, 'systems_reload', (('penetration', 1), ('citadel', 3))),
    'PISS110': Instruction('鱼雷装填与航速强化', '主动炮击命中增加 1 格。满 2 格后自动发动，鱼雷冷却缩短一回合，获得一次免费的剩余编队换位。',
                           2, 'torpedo_mobility', _MAIN, automatic=True),
    'PASB740': _SUPPORT,
    'PASB950': _SUPPORT,
    'PVSB720': _SUPPORT,
    'PASS710': Instruction('鱼雷及舰装作战准备', '鱼雷命中或受到敌方实际攻击各增加 1 格。满 2 格后在己方回合自动缩短鱼雷与已有舰装冷却。',
                           2, 'torpedo_gear', (('torpedo', 1), ('exposure', 1), ('other_exposure', 1)),
                           automatic=True),
    'PVSD710': Instruction('隐蔽舰装作战准备', '鱼雷命中增加 2 格，未开火且仍隐蔽地结束己方回合增加 1 格。满 4 格按 F，已有舰装冷却缩短一回合。',
                           4, 'consumables_reload', (('torpedo', 2), ('concealed', 1))),
}

RANGED_SECONDARY = frozenset(('gunnery', 'secondary_boost', 'ap_secondary', 'he_secondary'))
SUPPORT_KEYS = ('support_main', 'support_auxiliary', 'support_repair')
# Auxiliary-weapon support accelerates these three weapon systems.
WEAPON_TIMERS = frozenset(('torpedo', 'secondary', 'asw'))
WEAPON_COOLDOWNS = WEAPON_TIMERS | {'sonar_ping'}
NON_CONSUMABLES = WEAPON_COOLDOWNS | {'flight', 'burst', 'weapon_mode', 'torpedo_switch', 'combat_instruction', 'signature'}
LATOUCHE_HE_MM = 21

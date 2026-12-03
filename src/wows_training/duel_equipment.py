"""Curated Tier X loadouts. Durations, charges and damage here are card-game values."""
from dataclasses import dataclass, field, replace
import json
from math import ceil
from pathlib import Path
from . import duel_aa
from . import duel_instruction_rules as instruction_rules
from . import duel_native_gear as native_gear
from . import duel_recovery as recovery
from . import duel_shells as shells
from . import duel_sensors as sensors
from . import duel_sectors
from . import duel_signatures
from . import duel_timed
from . import duel_torpedoes as torpedoes
from . import duel_weapon_modes as weapon_modes
from .duel_fleet_catalog import HULLS
from .duel_card_rating import duel_probability_bonus
from .duel_instruction_rules import WEAPON_COOLDOWNS
from .duel_combat_metadata import COMBAT_PROFILES
from .duel_match import TURN_TIME_SECONDS, max_lane_gap, reload_turns
from .duel_sectors import firing_neighbor
from .duel_repair_metadata import REPAIR_PROFILES
from .duel_squadrons import AirPatrol, Hangar, air_weapon_forecast
from . import duel_smoke

OPENING_PREPARATION = json.loads(Path(__file__).with_name('duel_consumable_startup.json')
                                 .read_text(encoding='utf8'))['ships']

@dataclass(frozen=True)
class Ability:
    name: str
    text: str
    cost: int
    charges: int
    interval: int = 1


ABILITIES = {
    'smoke': Ability('烟幕发生器', '在当前位置铺设固定烟区，友舰可驶入接替。烟中可对共享视野内的目标开火。380 mm 及以上主炮开火时，本舰暴露至当前行动格结束。', 1, 1),
    'fuel_smoke': Ability('燃油烟幕', '烟幕随本舰全速移动，隐蔽时暂停驻点与旗舰掩护。可对已点亮目标开火，380 mm 及以上主炮开火会暴露本舰。', 1, 1),
    'creeping_smoke': Ability('徐进烟幕', '烟幕随本舰半速移动，隐蔽时暂停驻点与旗舰掩护。可对已点亮目标开火，380 mm 及以上主炮开火会暴露本舰。', 1, 1),
    'short_smoke': Ability('短发烟幕', '在当前阵位布放固定烟团，换入该位置的舰船也能借烟隐蔽。布烟舰下次遭到主动炮击时少受 2 点伤害。', 1, 2),
    'radar': Ability('监视雷达', '持续扫描本舰雷达覆盖的舰位，穿透烟幕、点亮水面敌舰并解除其静默戒备。友舰共享视野，炮击锁定目标时机动规避效果减弱。', 1, 2, 2),
    'hydro': Ability('水声搜索', '在原舰探雷半径内发现来雷。对舰距离达到 5 km 时，还能探测本区正对舰位，深潜目标另受深潜探测半径限制。启动时清除探雷半径内友舰的水雷和标定，并提供一次 2 点鱼雷减伤。', 1, 2),
    'torpedo': Ability('鱼雷齐射', '预判敌方舰位，鱼雷抵达时结算射程内的适用舰种。武装栏列出每路伤害与航行时间。', 1, 1),
    'torpedo_switch': Ability('切换鱼雷弹种', '普通鱼雷与深水鱼雷共用已装填的发射座。切换完成后可用新弹种发射。', 0, 1, 0),
    'torpedo_reload': Ability('鱼雷装填助推', '立即完成本舰正在进行的鱼雷装填。下次齐射可多覆盖 1 个舰位，最多 3 个。', 1, 1),
    'gun_reload': Ability('主炮装填助推', '本舰本回合主动攻击后可发动。立即就绪，可再次主动攻击。', 2, 1),
    'engine_boost': Ability('引擎增压', '启用后，前线转点或返港少花 1 指挥，最低免费。刚部署的本舰可立即就绪。本回合不能掩护或贡献争点权重，极速舰下一次换位免费。', 1, 1),
    'repair_party': Ability('维修小组', '为本舰恢复最多 2 点耐久。', 1, 2, 2),
    'pooled_repair': Ability('计时维修小组', '每使用 1 格维修额度恢复 1 点耐久。每次最多恢复 2 点。', 1, 1),
    'specialized_repair': Ability('特种维修小组', '为本舰恢复最多 3 点耐久。', 1, 2, 2),
    'precision_spotter': Ability('高精度侦察机', '本回合下一次主动炮击忽略瞄准减伤。远距打出能造成伤害的炮弹时，多 1 点火力。', 1, 3, 2),
    'pooled_smoke_short': Ability('计时烟幕 · 短放', '消耗 1 格烟幕，在当前阵位布烟。本舰下次遭到主动炮击时少受 2 点伤害。', 1, 1),
    'pooled_smoke_long': Ability('计时烟幕 · 持续布烟', '消耗 2 格烟幕。仅本舰隐蔽，开炮或下个己方回合开始时散烟。', 1, 1),
    'auxiliary_support': Ability('辅助与鱼雷武器协同', '鱼雷与反潜武器的冷却各缩短一回合。下次来袭中队多承受 1 点防空暴露，最多按 4 点结算。', 1, 3, 2),
    'support_main': Ability('支援主炮装填', '友舰的主炮冷却缩短两步，已开火的友舰可立即就绪。自用仅缩短已有冷却一步。', 1, 3, 3),
    'support_auxiliary': Ability('支援辅助武器', '缩短目标的副炮、鱼雷和反潜武器冷却。支援友舰缩短两步，自用缩短一步。', 1, 3, 3),
    'support_repair': Ability('支援维修整备', '现有消耗品冷却缩短一步。支援友舰最多恢复 2 点耐久，自用最多恢复 1 点。', 1, 2, 3),
    'flight': Ability('战术航空中队', '暂时解除一艘水面敌舰或已探测潜望镜目标的烟幕遮蔽，并造成 2 点航空伤害。敌方无掩护舰时也可对旗舰造成 1 点航空伤害。', 2, 2, 2),
    'secondary': Ability('副炮压制', '对一艘可见敌舰造成 1 点伤害。若目标正在掩护旗舰，则造成 2 点。', 1, 1),
    'burst': Ability('切换射击模式', '连射强化下一次主动炮击。开火后切回标准模式并开始装填。', 0, 3),
    'weapon_mode': Ability('切换改进炮弹', '按 F 切换普通弹或改进弹。', 0, 1, 0),
    'dive': Ability('紧急下潜', '深潜至下个己方回合开始，免受舰炮和航空攻击。鱼雷和声呐瞄准水面舰须有水听接触、已有声呐标定，或有水面友舰观测可见目标。期间不能炮击、反击、掩护或争点。', 1, 2, 2),
    'periscope': Ability('潜望镜深度', '从水面下潜至潜望镜深度，至下个己方回合开始时上浮。可发射鱼雷和声呐，不能炮击、反击、掩护或争点。被水声搜索或潜艇监视探测后可遭炮击。', 1, 2, 2),
    'sub_surveillance': Ability('潜艇监视', '探测潜望镜深度及深潜的敌艇，持续至其下个回合开始。分区对局中扫描范围为本舰所在战区。', 1, 2, 2),
    'hydrophone': Ability('水听器', '获得水面敌舰及潜望镜深度敌艇的方位，持续至其下个回合开始。鱼雷和声呐可瞄准接触目标，舰炮不能凭水听接触开火。', 1, 2),
    'sonar_ping': Ability('声呐标定', '标定一艘本舰鱼雷可瞄准的敌舰。其下次受到的鱼雷伤害增加 1 点，随后清除标定。', 1, 1),
    'asw': Ability('反潜攻击', '对一艘可见水面敌潜艇或已探测的水下敌艇造成 2 点反潜伤害。命中后目标保持原深度。', 1, 1),
    'hull_dcp': Ability('舰体损管', '扑灭本舰火灾、封堵进水，并清除水雷和声呐标定。', 1, 2),
    'hull_fighter': Ability('舰体战斗机', '使本舰获得空中掩护。下次遭到航空攻击时，伤害减少 1 点。若为航母中队出击，还会拦截该中队。', 1, 2),
}
TRAITS = {
    'armor': ('重装防护', '本舰每次舰炮交战受到的伤害减少 1 点。受到重炮穿甲主动攻击时无效。'),
    'heavy_torpedo': ('重雷齐射', '集中一路可发挥当前弹种的完整威力。武装栏列出各散布宽度的伤害。'),
    'piercing': ('重炮穿甲', '本舰主动舰炮攻击忽略目标的重装防护。短发烟幕和伏牌仍生效。'),
}
HEAVY_TORPEDO = replace(ABILITIES['torpedo'], name='重雷齐射')
STATUS = {
    'smoke': ('烟幕隐蔽', '烟幕阻挡目视侦察。380 mm 及以上主炮开火会使本舰立即暴露至当前行动格结束。'),
    'fuel_smoke': ('燃油烟幕', '本舰可全速转点，在烟中攻击已点亮的敌舰。380 mm 及以上主炮会暴露炮位。'),
    'creeping_smoke': ('徐进烟幕', '本舰可半速转点，在烟中攻击已点亮的敌舰。隐蔽时不能掩护或驻点。'),
    'short_smoke': ('短发烟幕', '本舰下次遭到主动攻击时，受到的伤害减少 2 点。'),
    'hydro': ('水声准备', '受到鱼雷伤害时减免 2 点。水声搜索提供的防护每次开启限用一次，离开覆盖范围后失效。'),
    'burst': ('连射就绪', '本舰下次主动炮击使用连射火力与连射装填时间。'),
    'weapon_mode_active': ('改进炮弹已装填', '本舰使用改进射击模式。再次按 F 可切回普通弹。'),
    'reloading': ('主炮装填', f'装填完成后可炮击和反击。每结束一个行动回合，装填推进 {TURN_TIME_SECONDS} 秒。'),
    'slow_reload': ('慢速装填', '主动炮击后，下个己方回合不能再次主动炮击，仍可在交战中反击。'),
    'precision_spotter': ('高精度侦察机', '本回合下一次主动炮击免瞄准减伤，远距有效炮击火力增加 1。'),
    'combat_instruction_ready': ('战斗指令已就绪', '可以按 F 或点击战斗指令发动。'),
    'combat_instruction_active': ('战斗指令生效', '本回合内适用本舰指令效果。生效期间不会重新充能。'),
    'auxiliary_aa': ('集中防空待命', '下次航空来袭的暴露增加 1 点。最晚于下个己方回合开始时失效。'),
    'initiative_prepared': ('静默戒备', '与敌舰发生下一次炮战时参与先制判定。雷达可解除戒备，最晚在下个己方回合结束时消失。'),
    'radar_emitting': ('雷达扫描', '持续扫描本舰当前覆盖的舰位。水面敌舰进入覆盖即被锁定。'),
    'hydro_emitting': ('水听扫描', '以本舰当前位置为中心探测敌舰与覆盖航线上的鱼雷。'),
    'radar_lock': ('雷达锁定', '敌方共享本舰视野。分区对局中，敌舰炮击本舰时准度提高，机动规避率减半。'),
    'evading': ('规避', '下次受到主动炮击时降低来袭火力。若没有交战，下个己方回合开始时消失。'),
    'swift_maneuver': ('高速换位', '本回合下一次换位免付指挥，仍受每回合最多一次换位的限制。'),
    'engine_boost': ('高速突入', '本回合不能被指定为掩护舰。'),
    'mined': ('水雷标记', '本舰首次主动攻击后受到 2 点伤害。己方回合结束时清除标记。'),
    'boosted': ('英雄单位', '本舰本回合火力增加 2 点，回合结束时受到 1 点伤害。'),
    'dive': ('深潜', '对水面舰射击需友舰观测、水听接触或已有标定。被探测后可遭反潜或水下鱼雷攻击。下个己方回合开始时上浮。'),
    'periscope': ('潜望镜深度', '可发射鱼雷与声呐，不能炮击、反击、掩护或争点。被探测后可遭炮击。下个己方回合开始时上浮。'),
    'sub_detected': ('已被探测', '敌方已掌握本艇位置，可进行相应深度的攻击。下个己方回合开始时解除。'),
    'hydrophone_contact': ('水听接触', '敌方水听器已获得方位，可引导鱼雷和声呐。下个己方回合开始时解除。'),
    'sonar_ping': ('声呐标定', '本舰下次受到的鱼雷伤害增加 1 点，随后清除标定。水声搜索或损管也可清除。'),
    'signature_boost': ('专属技强化', '增加的火力持续至本回合结束。'),
    'merit_boost': ('成就强化', '增加的火力持续至本回合结束。'),
    'suppressed': ('主炮受压制', '炮击及反击火力降低 2 点，最低为 0。该舰的回合结束时解除。'),
    'deployment_discount': ('优先部署', '本牌首次投入战区时享受指挥减免，结算后恢复原价。'),
    'contest_bonus': ('佯动争点', '本回合驻守时，该舰的争夺权重额外增加 1。'),
    'achievement_fire': ('舰体起火', '该舰每次己方回合结束时受到 1 点火灾伤害，可用损管扑灭。'),
    'flooding': ('舰体进水', '本舰下个己方回合结束时损失 1 点耐久。损管可提前封堵进水。此伤害全部计入可维修损伤。'),
    'air_cover': ('空中掩护', '减少下一次航空来袭的 1 点伤害并拦截进攻中队，随后消耗。'),
    'timed_heal': ('维修进行中', '回合结束时按本次预留的秒数恢复可维修伤害。'),
    'timed_spotter': ('观测机升空', '本回合按本舰观测机的倍率延长射程。'),
    'timed_gun_reload': ('装填助推生效', '本回合首次主动炮击后可再次就绪。'),
}


@dataclass
class Equipment:
    hull: str
    charges: dict = field(init=False)
    cooldowns: dict = field(init=False)
    opening_wait: dict = field(default_factory=dict)
    personal_smoke: str = ''
    smoke_cover: dict | None = None
    smoke_revealed: bool = False
    gun_smoke_bloom: bool = False
    hydro_manual: bool = False
    hydro_sources: set = field(default_factory=set)
    spent_hydro_sources: set = field(default_factory=set)
    hydro_activation: int = 0
    burst: bool = False
    alternate_mode: bool = False
    special_mode_ammo: int = 0
    mode_followup_block: int = -1
    reloading: int = 0
    slow_reload: int = 0
    precision_spotter: bool = False
    instruction_progress: int = 0
    instruction_updated: bool = False
    instruction_active: bool = False
    smoke_pool: int = native_gear.SMOKE_POOL
    repair_pool: int = 4
    auxiliary_aa: bool = False
    sprinted: bool = False
    free_reposition: bool = False
    timed_remaining: dict = field(default_factory=dict)
    timed_enabled: set = field(default_factory=set)
    timed_minimum_locked: set = field(default_factory=set)
    timed_heal_seconds: float = 0
    timed_scout: bool = False
    timed_repeat_shot: bool = False
    evading: bool = False
    initiative_prepared: bool = False
    radar_designated: bool = False
    radar_area: bool = False
    radar_flank_index: int = 0
    radar_flank_target: str | None = None
    sonar_area: bool = False
    sensor_ticks: dict = field(default_factory=dict)
    depth: str = 'surface'
    directly_detected: bool = False
    contact: bool = False
    pinged: bool = False
    signature_attack: int = 0
    air_cover: bool = False
    reload_spread: bool = False
    torpedo_battery: torpedoes.LauncherBattery | None = field(init=False, default=None)
    aa_exposure: dict = field(default_factory=dict)
    aa_recovery_debt: set = field(default_factory=set)
    hybrid_refit: int = 0
    hangar: Hangar | None = field(init=False, default=None)

    def __post_init__(self):
        hull = HULLS.get(self.hull)
        keys = ()
        if hull:
            keys = tuple(key for key in hull['abilities'] if key != 'squadron')
            if 'torpedo' in keys:
                self.torpedo_battery = torpedoes.battery_for(hull['ship_id'])
                if self.torpedo_battery:
                    keys += ('torpedo_switch',)
            self.timed_remaining = {key: row['capacity_s'] for key, row in duel_timed.profile(hull['ship_id']).items()}
            self.special_mode_ammo = weapon_modes.limited_stock(weapon_modes.profile(hull['ship_id']))
            if 'squadron' in hull['abilities']:
                self.hangar = Hangar(hull['ship_id'])
                keys += tuple(self.hangar.actions)
            keys += ('signature',)
        self.charges = {key: self.definition(key).charges for key in keys}
        self.cooldowns = dict.fromkeys(self.charges, 0)
        if hull:
            self.opening_wait = {key: row['seconds'] for key, row in
                                 OPENING_PREPARATION.get(hull['ship_id'], {}).items() if key in self.charges}

    def advance_opening(self):
        self.opening_wait = {key: seconds - TURN_TIME_SECONDS for key, seconds in self.opening_wait.items()
                             if seconds > TURN_TIME_SECONDS}

    def definition(self, key):
        if key in ('hull_dcp', 'hydro', 'radar'):
            data = sensors.profile(HULLS.get(self.hull, {}).get('ship_id'), key)
            if data:
                base = ABILITIES[key]
                name = base.name
                if key == 'hull_dcp' and data['charges'] > 0:
                    name = '快速损害管制小组' if data['cooldown_s'] <= 60 else '限次损害管制小组'
                return replace(base, name=name, charges=1 if data['charges'] < 0 else data['charges'],
                               interval=max(1, ceil(data['cooldown_s'] / (2 * TURN_TIME_SECONDS))))
        if key in duel_timed.GEAR:
            name, text = duel_timed.GEAR[key]
            return Ability(name, text, 0, 1, 0)
        if key in ('repair_party', 'specialized_repair'):
            native = REPAIR_PROFILES.get(HULLS.get(self.hull, {}).get('ship_id'), {}).get('selected')
            if native and native['timing'] == 'charged':
                base = ABILITIES[key]
                name = '特化维修小组' if key == 'repair_party' and native['title_id'] == 'PCY010_RegenCrew_Eheal_Premium' else base.name
                return replace(base, name=name, text='按本舰维修属性和仍可恢复的伤害回复耐久。', charges=native['charges'],
                               interval=max(1, ceil(native['cooldown_s'] / (2 * TURN_TIME_SECONDS))))
        if self.hangar and key in self.hangar.actions:
            return self.hangar.actions[key]
        if key == 'signature':
            sig = HULLS[self.hull]['signature']
            return Ability(sig['name'], sig['text'], sig['cost'], 1)
        if key == 'combat_instruction':
            return Ability(self.instruction.name, self.instruction.text, 0, 1, 0)
        if key == 'burst' and self.native_burst:
            mode = weapon_modes.profile(HULLS[self.hull]['ship_id'])
            shots = mode['shots_count']
            text = (f'按 F 切换主炮模式。下一次主动炮击连续齐射 {shots} 次，火力增加 {shots}。'
                    f'连射后装填 {mode["full_reload_s"]:g} 秒，需 {reload_turns(mode["full_reload_s"])} 个行动回合。')
            if mode['dispersion_factor'] != 1:
                text += f'连射散布缩小 {(1 - mode["dispersion_factor"]) * 100:g}%。'
            if mode['range_factor'] < 1:
                text += f'连射射程缩短至 {mode["range_km"]:.2f} 公里。'
            if maximum := weapon_modes.limited_stock(mode):
                text += f'连射优先使用库存中的 {maximum} 枚改进型 AP，用尽后装填普通 AP。'
            return Ability('切换射击模式', text, 0, 1, 0)
        if key == 'weapon_mode':
            mode = weapon_modes.profile(HULLS[self.hull]['ship_id'])
            return replace(ABILITIES[key], text=weapon_modes.description(mode))
        if key == 'secondary' and self.instruction and self.instruction.effect in instruction_rules.RANGED_SECONDARY:
            text = '对副炮射程内的可见敌舰造成 1 点伤害，命中掩护舰造成 2 点。'
            if self.instruction.effect in ('secondary_boost', 'ap_secondary'):
                text += '战斗指令开启后可打远舰位，伤害增加 1。'
            if self.instruction.effect == 'he_secondary':
                text += '已核验的装甲超过本舰副炮穿深时碎弹。'
            return replace(ABILITIES[key], text=text)
        return HEAVY_TORPEDO if key == 'torpedo' and 'heavy_torpedo' in self.traits else ABILITIES[key]

    @property
    def ship_index(self):
        return HULLS.get(self.hull, {}).get('ship_index')

    @property
    def instruction(self):
        return native_gear.INSTRUCTIONS.get(self.ship_index)

    @property
    def active_instruction(self):
        return self.instruction.effect if self.instruction_active else None

    @property
    def native_burst(self):
        return native_gear.BURSTS.get(self.ship_index)

    @property
    def burst_bonus(self):
        return ((self.native_burst or {}).get('shots_count', 2)) if self.burst else 0

    def reusable(self, key):
        if key in WEAPON_COOLDOWNS:
            return True
        if key in ('hull_dcp', 'hydro', 'radar'):
            data = sensors.profile(HULLS.get(self.hull, {}).get('ship_id'), key)
            return bool(data and data['charges'] < 0)
        return (key in ('combat_instruction', 'pooled_repair', 'weapon_mode', 'torpedo_switch') or key in native_gear.POOLED_SMOKE
                or key in duel_timed.GEAR
                or key == 'burst' and bool(self.native_burst))

    def expire_active(self):
        self.precision_spotter = self.instruction_active = False

    @property
    def traits(self):
        return HULLS[self.hull]['traits'] if self.hull in HULLS else ()

    @property
    def hydro(self):
        return self.hydro_manual or bool(self.hydro_sources - self.spent_hydro_sources)

    @hydro.setter
    def hydro(self, value):
        self.hydro_manual = value
        if not value:
            self.spent_hydro_sources.update(self.hydro_sources)

    @property
    def radar_locked(self):
        return self.radar_designated or self.radar_area

    @radar_locked.setter
    def radar_locked(self, value):
        self.radar_designated = value

    @property
    def detected(self):
        return self.directly_detected or self.sonar_area and self.submerged

    @detected.setter
    def detected(self, value):
        self.directly_detected = value

    @property
    def submerged(self):
        return self.depth != 'surface'

    @property
    def air_target(self):
        return not self.submerged or self.depth == 'periscope' and self.detected

    @property
    def physical_smoke(self):
        if self.smoke_cover:
            return self.smoke_cover['kind']
        return self.personal_smoke if self.personal_smoke in duel_smoke.KINDS else ''

    @property
    def smoke_exposed(self):
        return (self.radar_locked or self.sonar_area or self.directly_detected
                or self.smoke_revealed or self.gun_smoke_bloom)

    @property
    def screened(self):
        return bool(self.smoke_cover and not self.smoke_exposed)

    @property
    def smoke(self):
        if self.physical_smoke and not self.smoke_exposed:
            return self.physical_smoke
        return 'short_smoke' if self.personal_smoke == 'short_smoke' else ''

    @smoke.setter
    def smoke(self, value):
        self.personal_smoke = value

    def reveal_smoke(self):
        self.smoke_revealed = True

    @property
    def hidden(self):
        if self.submerged:
            return self.depth == 'deep' or not self.detected
        return bool(self.physical_smoke and not self.smoke_exposed)

    def refresh(self):
        self.timed_minimum_locked.clear()
        self.smoke = ''
        if self.torpedo_battery:
            self.torpedo_battery.fired_this_turn = False
        self.hydro_manual = self.sprinted = self.detected = self.contact = False
        self.evading = self.free_reposition = False
        self.auxiliary_aa = False
        self.expire_active()
        instruction = self.instruction
        if instruction and 0 < self.instruction_progress < instruction.maximum and not self.instruction_updated:
            self.instruction_progress = max(0, self.instruction_progress-instruction.idle_decay)
        self.instruction_updated = False
        self.depth = 'surface'
        self.slow_reload = max(0, self.slow_reload-1)
        for key in self.cooldowns:
            if key not in WEAPON_COOLDOWNS:
                self.cooldowns[key] = max(0, self.cooldowns[key]-1)
        if self.hangar:
            self.hangar.refresh(self.charges, self.cooldowns, self.aa_recovery_debt)
        if self.hybrid_refit:
            self.hybrid_refit -= 1
            if not self.hybrid_refit:
                self.charges['flight'] = min(self.definition('flight').charges, self.charges['flight'] + 1)

    def view(self, card):
        abilities = []
        opening = OPENING_PREPARATION.get(card.spec.ship_id, {})
        for key, count in self.charges.items():
            spec = self.definition(key)
            entry = dict(key=key, name=spec.name, text=spec.text, cost=spec.cost, charges=count,
                         max_charges=spec.charges, cooldown=self.cooldowns[key], cooldown_turns=spec.interval,
                         cooldown_unit='action_turn' if key in WEAPON_COOLDOWNS else 'owner_turn',
                         scope='hull', effect=key)
            if key in opening:
                remaining = self.opening_wait.get(key, 0)
                entry.update(initial_delay_s=opening[key]['seconds'], initial_remaining_s=remaining,
                             initial_remaining_turns=ceil(remaining / TURN_TIME_SECONDS))
            if self.hangar and key in self.hangar.actions:
                group = self.hangar.groups[spec.group]
                entry.update(scope='squadron',effect=spec.effect,squadron=spec.group,
                             squadron_label=group['name']+' · '+group['aircraft'])
            if key == 'flight' or entry['effect'] == 'squadron':
                entry.update(aa_exposure=self.aa_exposure.get(key,0), aa_limit=duel_aa.EXPOSURE_LIMIT,
                             aa_recovery_delayed=key in self.aa_recovery_debt, hybrid_refit=self.hybrid_refit)
            if key in duel_smoke.KINDS:
                entry['smoke_profile'] = dict(duel_smoke.profile(card.spec.ship_id, key))
            if key in ('radar', 'hydro', 'hull_dcp'):
                data = sensors.profile(card.spec.ship_id, key)
                if data:
                    entry['native'] = dict(data)
                    if data['charges'] < 0:
                        entry.update(unlimited=True, charges=None, max_charges=None)
                    if key != 'hull_dcp':
                        entry['active_turns'] = self.sensor_ticks.get(key, 0)
            if key in WEAPON_COOLDOWNS:
                if key == 'torpedo':
                    entry.update(torpedoes.profile(card))
                    if battery := entry.get('battery'):
                        loading = ceil(battery['reload_remaining_s'] / TURN_TIME_SECONDS) if not battery['ready_launchers'] else 0
                        entry['cooldown'] = max(entry['cooldown'], loading, battery['switch_remaining_turns'])
                else:
                    native = auxiliary_weapon(card, key)
                    entry.update(range_km=native.get('range_km'), reload_seconds=native.get('reload_s'),
                                 reload_turns=reload_turns(native.get('reload_s', TURN_TIME_SECONDS)))
                entry.update(weapon=True, unlimited=True, charges=None, max_charges=None,
                             cooldown_turns=entry['reload_turns'])
            if key == 'torpedo_switch':
                battery = self.torpedo_battery
                entry.update(cooldown=max(entry['cooldown'], battery.switch_remaining_turns), unlimited=True,
                             charges=None, max_charges=None, cooldown_unit='action_turn',
                             cooldown_turns=battery.switch_turns)
            if self.reusable(key):
                entry['reusable'] = True
            if key == 'combat_instruction':
                entry.update(charge_progress=self.instruction_progress, charge_max=self.instruction.maximum,
                             instruction_effect=self.instruction.effect, auto_trigger=self.instruction.automatic)
                if not self.instruction.automatic:
                    entry['hotkey'] = 'F'
            if key in ('weapon_mode', 'burst') and (mode := weapon_modes.profile(card.spec.ship_id)):
                entry.update(hotkey='F', native=weapon_modes.view(mode),
                             mode_active=self.alternate_mode if key == 'weapon_mode' else self.burst)
                if maximum := weapon_modes.limited_stock(mode):
                    entry.update(special_ammo_remaining=self.special_mode_ammo, special_ammo_max=maximum)
            if key == 'precision_spotter':
                entry['native'] = dict(native_gear.PRECISION_SPOTTER)
            if key in duel_timed.GEAR:
                entry.update(duel_timed.view(self, card.spec.ship_id, key))
            if key in native_gear.POOLED_SMOKE:
                entry.update(pool_remaining=self.smoke_pool, pool_max=native_gear.SMOKE_POOL,
                             pool_cost=native_gear.POOLED_SMOKE[key])
                entry['native'] = dict(available_time_s=80, minimum_time_s=10, cooldown_s=30)
            if key == 'pooled_repair':
                entry.update(pool_remaining=self.repair_pool, pool_max=4, pool_cost=1)
                entry['native'] = dict(available_time_s=100, minimum_time_s=14, cooldown_s=40)
            if key == 'auxiliary_support':
                entry['native'] = dict(torpedo_reload_factor=.8, asw_reload_factor=.8, aa_progress_bonus=1.67)
            abilities.append(entry)
        traits = [dict(key=k, name=TRAITS[k][0], text=TRAITS[k][1]) for k in self.traits]
        if self.hull in HULLS:
            sig = HULLS[self.hull]['signature']
            traits.append(dict(key='signature', name=sig['name'], text=sig['text']))
        flags = (self.smoke, 'hydro' if self.hydro else '', 'burst' if self.burst else '',
                 'timed_heal' if self.timed_heal_seconds else '',
                 'timed_spotter' if self.timed_scout else '',
                 'timed_gun_reload' if self.timed_repeat_shot else '',
                 'weapon_mode_active' if self.alternate_mode else '',
                 'reloading' if self.reloading else '', 'engine_boost' if self.sprinted else '',
                 'precision_spotter' if self.precision_spotter else '',
                 'combat_instruction_active' if self.instruction_active else '',
                 'combat_instruction_ready' if self.instruction and self.instruction_progress == self.instruction.maximum else '',
                 'auxiliary_aa' if self.auxiliary_aa else '',
                 'slow_reload' if self.slow_reload else '', 'initiative_prepared' if self.initiative_prepared else '',
                 'radar_lock' if self.radar_locked else '', 'evading' if self.evading else '',
                 'swift_maneuver' if self.free_reposition else '',
                 'mined' if card.mined else '', 'boosted' if card.boosted else '',
                 'dive' if self.depth == 'deep' else 'periscope' if self.depth == 'periscope' else '',
                 'sub_detected' if self.detected else '', 'hydrophone_contact' if self.contact else '',
                 'sonar_ping' if self.pinged else '',
                 'signature_boost' if self.signature_attack else '', 'merit_boost' if card.merit_bonus else '',
                 'suppressed' if card.suppressed else '', 'deployment_discount' if card.deployment_discount else '',
                 'contest_bonus' if card.contest_bonus else '',
                 'achievement_fire' if card.burn_turns else '',
                 'flooding' if card.flood_turns else '',
                 'air_cover' if self.air_cover else '')
        if self.personal_smoke == 'short_smoke' and self.smoke != 'short_smoke':
            flags += ('short_smoke',)
        flags += tuple(key+'_emitting' for key in ('radar','hydro') if self.sensor_ticks.get(key,0))
        statuses = [dict(key=k,name=STATUS[k][0],text=STATUS[k][1]) for k in flags if k]
        if self.instruction and self.instruction.automatic:
            for marker in statuses:
                if marker['key'] == 'combat_instruction_ready':
                    marker['text'] = '将于有合适行动的己方回合自动发动。'
        cover = dict(self.smoke_cover, screened=self.screened) if self.smoke_cover else None
        return dict(abilities=abilities, traits=traits, statuses=statuses, smoke_cover=cover,
                    squadrons=self.hangar.view(self) if self.hangar else [],
                    depth=self.depth, detected=self.detected, hydrophone_contact=self.contact,
                    aa_effective=duel_aa.effective_strength(card) if self.hull in HULLS else None)


def can_attack(card):
    gear = card.equipment
    return card.spec.attack > 0 and card.ready and not gear.submerged and not (gear.reloading or gear.slow_reload)


def can_guard(card):
    return not card.attacked and not card.equipment.submerged and not card.equipment.hidden and not card.equipment.sprinted


def _torpedo_target(attacker, target, allies):
    unit = target.equipment
    if unit.depth == 'deep':
        return attacker.equipment.submerged and unit.detected
    if unit.depth == 'periscope':
        return unit.contact or unit.detected
    if attacker.equipment.depth == 'deep':
        surface_spotter = any(not ship.equipment.submerged for ship in allies)
        return unit.contact or unit.pinged or surface_spotter and not unit.hidden
    return True


def _hydro_contact(unit):
    return not unit.contact and not unit.detected and unit.depth != 'deep'


def auxiliary_weapon(card, key):
    return COMBAT_PROFILES.get(str(card.spec.ship_id), {}).get('auxiliary_weapons', {}).get(key, {})


def _targets(key, c, allies, enemies, chart=None, seat=None):
    sectors = chart is not None and chart.sectors is not None
    if sectors and key in ('hydrophone', 'sub_surveillance'):
        # The availability of a sweep must not give away an unobserved submarine.
        return [None]
    if key == 'smoke':
        return [c.uid] if not c.equipment.submerged else []
    if key in ('fuel_smoke', 'creeping_smoke'):
        active = (c.equipment.smoke_cover or {}).get('kind') == key
        return [] if c.equipment.submerged or active else [None]
    if key in ('radar','hydro'):
        return [] if c.equipment.sensor_ticks.get(key,0) else [None]
    if key == 'sub_surveillance':
        return [None] if any(s.equipment.submerged and not s.equipment.detected for s in enemies) else []
    if key == 'hydrophone':
        return [None] if any(_hydro_contact(s.equipment) for s in enemies) else []
    if key == 'torpedo_reload':
        return [None] if c.equipment.cooldowns.get('torpedo', 0) else []
    if key == 'gun_reload':
        return [None] if c.attacked and not c.ready else []
    if key == 'engine_boost':
        return [None] if not c.attacked and not c.ready and not (c.equipment.reloading or c.equipment.slow_reload) else []
    if key in ('repair_party', 'specialized_repair', 'pooled_repair'):
        if key == 'pooled_repair' and c.equipment.repair_pool <= 0:
            return []
        if key != 'pooled_repair' and recovery.has_native_repair(c):
            return [None] if recovery.repair_work(c) > 0 else []
        return [None] if c.hp < c.spec.hp else []
    if key == 'precision_spotter':
        return [None] if can_attack(c) and not c.equipment.precision_spotter else []
    if key in native_gear.POOLED_SMOKE:
        return [None] if c.equipment.smoke_pool >= native_gear.POOLED_SMOKE[key] and not c.equipment.smoke else []
    if key == 'auxiliary_support':
        reloads = any(c.equipment.cooldowns.get(k, 0) for k in ('torpedo', 'asw'))
        aircraft = any(u.equipment.hangar or 'flight' in u.equipment.charges for u in enemies)
        return [None] if reloads or aircraft and not c.equipment.auxiliary_aa else []
    if key in instruction_rules.SUPPORT_KEYS:
        return [ally.uid for ally in allies if not ally.equipment.submerged and
                (not sectors or chart.actual_sector(seat,c)==chart.actual_sector(seat,ally))]
    if key == 'combat_instruction':
        eq, rule = c.equipment, c.equipment.instruction
        if rule.automatic or eq.instruction_active or eq.instruction_progress < rule.maximum:
            return []
        if rule.effect in ('systems_reload', 'gun_reload', 'consumables_reload'):
            gun = c.attacked or eq.slow_reload or eq.reloading
            gear = _cooling_consumables(eq)
            return [None] if (gun and rule.effect != 'consumables_reload'
                              or gear and rule.effect != 'gun_reload') else []
        if rule.effect in ('gunnery', 'ap_accuracy'):
            return [None] if can_attack(c) else []
        return [None] if any(not u.equipment.hidden for u in enemies) else []
    if key == 'hull_dcp':
        return [None] if c.mined or c.equipment.pinged or c.burn_turns or c.flood_turns else []
    if key == 'hull_fighter':
        return [] if c.equipment.air_cover else [None]
    if key == 'flight':
        return [s.uid for s in enemies if s.equipment.air_target] + ([] if any(s.guard for s in enemies) else ['flagship'])
    if key in ('dive', 'periscope'):
        return [] if c.equipment.submerged else [None]
    if key in ('asw', 'secondary'):
        reach_km = auxiliary_weapon(c,key).get('range_km')
        boosted = key=='secondary' and c.equipment.active_instruction in ('secondary_boost','ap_secondary')
        if sectors:
            # Ship-dropped depth charges share a berth's close engagement band.
            limit = max(20. if boosted else 0., reach_km or 5.)
            zone = chart.actual_sector(seat,c)
            candidates = [s for s in enemies if chart.separation_km(seat,c.uid,1-seat,s.uid)<=limit and
                          firing_neighbor(chart,zone,chart.actual_sector(1-seat,s))]
        else:
            lane = torpedoes.lane_of(c, allies)
            reach = torpedoes.LANES-1 if boosted else max_lane_gap(reach_km)
            candidates = [ship for i,ship in enumerate(torpedoes.occupied_lanes(enemies)) if ship and abs(lane-i)<=reach]
        if key == 'secondary':
            return [ship.uid for ship in candidates if not ship.equipment.hidden]
        return [ship.uid for ship in candidates if ship.spec.ship_class == 'SS'
                and (ship.equipment.detected or not ship.equipment.hidden)]
    if key == 'sonar_ping':
        return [s.uid for s in enemies if not s.equipment.pinged and _torpedo_target(c, s, allies) and
                (not sectors or chart.separation_km(seat,c.uid,1-seat,s.uid) <= (torpedoes.profile(c).get('range_km') or 5.))]
    if key in ('burst', 'weapon_mode'):
        return [None] if not (c.equipment.reloading or c.equipment.slow_reload) and not c.attacked else []
    return [None]


def ability_actions(c, p, enemy, unseen=(), *, chart=None, seat=None):
    result = []
    reserve = chart and chart.in_reserve(seat, c)
    for key, charges in c.equipment.charges.items():
        if reserve and (key in ('torpedo','secondary','asw','sonar_ping','flight') or
                key == 'signature' and HULLS[c.equipment.hull]['signature']['effect'] in
                ('strike','reveal','strip','flank','disrupt','ambush')):
            continue
        if key in c.equipment.opening_wait:
            continue
        if key in duel_timed.GEAR:
            if (p.withdraw_open and not c.equipment.submerged and key not in c.equipment.timed_minimum_locked
                    and c.equipment.timed_remaining.get(key, 0) > 0):
                result.append(dict(type='ability', card=c.uid, ability=key))
            continue
        if not charges and key not in WEAPON_COOLDOWNS:
            continue
        if c.equipment.cooldowns[key] or c.equipment.definition(key).cost > p.energy:
            continue
        if key == 'torpedo':
            if chart is None or not chart.sectors:
                result.extend(torpedoes.shots(c, p, enemy, unseen))
            continue
        if key == 'torpedo_switch' and c.equipment.torpedo_battery.switch_remaining_turns:
            continue
        if c.equipment.submerged and (key in ('gun_reload', 'engine_boost', 'fuel_smoke', 'secondary') or
                key == 'signature' and HULLS[c.equipment.hull]['signature']['effect'] in
                ('strike', 'reveal', 'strip', 'flank')):
            continue
        if c.equipment.hangar and key in c.equipment.hangar.actions:
            targets = c.equipment.hangar.targets(key, c, p.board, enemy.board)
        elif key == 'signature':
            sig = HULLS[c.equipment.hull]['signature']
            targets = duel_signatures.targets(sig,c,p,enemy)
            if chart and chart.sectors and sig['effect'] in ('veil','screening','mend'):
                supported = {s.uid for s in p.board if chart.actual_sector(seat,s)==chart.actual_sector(seat,c)}
                targets = [uid for uid in targets if uid in supported]
            elif chart and chart.sectors and sig['effect'] in ('strike','reveal','strip','disrupt','ambush'):
                reach = torpedoes.profile(c)['range_km'] if sig['effect']=='ambush' else weapon_modes.gun_range(c)
                zone = chart.actual_sector(seat,c)
                near = {s.uid for s in enemy.board if chart.separation_km(seat,c.uid,1-seat,s.uid)<=(reach or 5.) and
                        firing_neighbor(chart,zone,chart.actual_sector(1-seat,s))}
                targets = [uid for uid in targets if uid in near]
        elif key == 'engine_boost' and p.withdraw_open and not c.equipment.sprinted:
            targets = [None]
        else:
            targets = _targets(key, c, p.board, enemy.board, chart, seat)
        for target in targets:
            act = dict(type='ability',card=c.uid,ability=key)
            if target is not None:
                act['target'] = target
            result.append(act)
    return result


def _smoke(card, kind):
    card.equipment.smoke = kind
    if card.equipment.hidden:
        card.guard = False


def gain_instruction(game, seat, card, trigger):
    eq = card.equipment
    rule = eq.instruction
    if not rule or eq.instruction_active or eq.instruction_progress == rule.maximum:
        return
    gain = rule.gain(trigger)
    if not gain:
        return
    eq.instruction_progress = min(rule.maximum, eq.instruction_progress + gain)
    eq.instruction_updated = True
    if eq.instruction_progress == rule.maximum:
        if not card.off_board and not auto_instruction(game, seat, card):
            game._event('status', seat, f'{card.spec.name}的战斗指令已就绪', card=card.uid,
                        target=card.uid, key='combat_instruction_ready')


def end_instruction(game, seat, card):
    if not card.off_board and not card.attacked and card.equipment.hidden:
        gain_instruction(game, seat, card, 'concealed')
    card.equipment.expire_active()


def _cooling_consumables(gear):
    return any(left and key not in instruction_rules.NON_CONSUMABLES for key, left in gear.cooldowns.items())


def _reduce_cooldowns(gear, keys, steps=1):
    for key in keys:
        if key in gear.cooldowns:
            gear.cooldowns[key] = max(0, gear.cooldowns[key]-steps)
            if key == 'torpedo' and gear.torpedo_battery:
                gear.torpedo_battery.advance_loading(steps * TURN_TIME_SECONDS)


def reduce_consumable_cooldowns(gear):
    _reduce_cooldowns(gear, gear.cooldowns.keys()-instruction_rules.NON_CONSUMABLES)


def auto_instruction(game, seat, card):
    eq, rule = card.equipment, card.equipment.instruction
    if (not rule or not rule.automatic or eq.instruction_progress < rule.maximum or eq.instruction_active
            or game.active != seat or card.off_board or not card.hp):
        return False
    player = game._players[seat]
    torpedo = eq.cooldowns.get('torpedo', 0)
    effect = rule.effect
    if effect == 'ap_damage' and not can_attack(card):
        return False
    if effect == 'gun_reload' and not (card.attacked or eq.reloading or eq.slow_reload):
        return False
    if effect == 'torpedo_mobility' and not (torpedo or not player.repositioned and eq.depth != 'deep'):
        return False
    if effect == 'torpedo_gear' and not (torpedo or _cooling_consumables(eq)):
        return False
    _activate_instruction(game, seat, card)
    game._event('ability', seat, f'{card.spec.name}自动发动{rule.name}',
                card=card.uid, target=card.uid, key='combat_instruction', ability='combat_instruction', automatic=True)
    return True


def _activate_instruction(game, seat, card):
    eq = card.equipment
    eq.instruction_progress, eq.instruction_active = 0, True
    effect = eq.instruction.effect
    if effect in ('systems_reload', 'gun_reload') and (card.attacked or eq.reloading or eq.slow_reload):
        card.ready = True
        eq.reloading = eq.slow_reload = 0
    if effect in ('systems_reload', 'consumables_reload', 'torpedo_gear'):
        reduce_consumable_cooldowns(eq)
    if effect in ('secondary_boost', 'ap_secondary', 'he_secondary'):
        eq.cooldowns['secondary'] = 0
    if effect in ('torpedo_mobility', 'torpedo_gear'):
        _reduce_cooldowns(eq, ('torpedo',))
    if effect == 'torpedo_mobility' and not game._players[seat].repositioned and eq.depth != 'deep':
        eq.free_reposition = True


def _apply_support(game, seat, card, target, key):
    ally = target is not card
    gear = target.equipment
    if key == 'support_main':
        gear.reloading = max(0, gear.reloading-(2 if ally else 1))
        gear.slow_reload = max(0, gear.slow_reload-(2 if ally else 1))
        if ally and target.attacked and not (gear.reloading or gear.slow_reload):
            target.ready = True
    elif key == 'support_auxiliary':
        _reduce_cooldowns(gear, instruction_rules.WEAPON_TIMERS, 2 if ally else 1)
    else:
        reduce_consumable_cooldowns(gear)
        amount = recovery.repair_ship(target, cap=2 if ally else 1)
        if amount:
            game._event('heal', seat, f'{target.spec.name}获支援，恢复 {amount} 点耐久',
                        card=card.uid, target=target.uid, target_seat=seat, amount=amount)
    gain_instruction(game, seat, card, 'support_ally' if ally else 'support_self')


def _secondary_damage(card, target, allies, enemies):
    eq = card.equipment
    damage = 2 if target.guard else 1
    if eq.active_instruction in ('secondary_boost', 'ap_secondary'):
        return damage + 1
    if not eq.instruction or eq.instruction.effect != 'he_secondary':
        return damage
    gap = abs(torpedoes.lane_of(card,allies)-torpedoes.lane_of(target,enemies))
    plate = shells.armor_profile(target.spec.ship_id)['midsection_mm' if gap else 'bow_mm']
    boosted = eq.active_instruction == 'he_secondary'
    if plate is not None and plate > instruction_rules.LATOUCHE_HE_MM * (1.6 if boosted else 1):
        return 0
    return max(0, damage-int(target.equipment.evading and not boosted))


def weapon_forecast(game, seat, card, key, target):
    if key not in ('asw','secondary'):
        return air_weapon_forecast(game,seat,card,key,target)
    if target is None:
        return None
    if key == 'asw':
        damage = 2
    else:
        damage = _secondary_damage(card,target,game._players[seat].board,game._players[1-seat].board)
    if damage:
        damage += card.ordnance_bonus
    forecast = duel_sectors.guaranteed_forecast(target,hit_bonus=duel_probability_bonus(card.spec.rarity)[0])
    return dict(forecast, damage=damage, expected_damage=round(min(damage,target.hp)*forecast['hit_chance'],2))


def weapon_previews(game, seat, legal):
    result, air_torpedoes = {}, {}
    if seat is None:
        return result, air_torpedoes
    actors = {card.uid: card for card in game._players[seat].board}
    targets = {card.uid: card for card in game._players[1-seat].board}
    for order in legal:
        uid = order.get('target')
        if order['type'] != 'ability' or uid != 'flagship' and uid not in targets:
            continue
        card = actors[order['card']]
        key = order['ability']
        preview = weapon_forecast(game,seat,card,key,targets.get(uid))
        if preview is not None:
            result.setdefault(card.uid,{}).setdefault(key,{})[uid] = preview
            if preview.get('air_torpedo'):
                air_torpedoes.setdefault(card.uid,{}).setdefault(key,{})[uid] = preview
    return result, air_torpedoes


def activate(game, seat, c, key, target, *, sector=None, airborne=False):
    """Apply a legal equipment action already validated against the current revision."""
    if key in duel_timed.GEAR:
        duel_timed.toggle(game, seat, c, key)
        return
    p, enemy = game._players[seat], game._players[1-seat]
    eq = c.equipment
    a = eq.definition(key)
    unit = next((s for s in p.board + enemy.board if s.uid == target), None)
    if not airborne:
        p.energy -= a.cost
        if not eq.reusable(key):
            eq.charges[key] -= 1
        eq.cooldowns[key] = a.interval
    if sector is not None:
        if eq.hangar:
            eq.hangar.flown = eq.hangar.active = a.group
        game.conquest.air_patrols.append(AirPatrol(seat, c.uid, key, sector))
        destination = '敌方本阵' if sector == 'home' else sector+' 点'
        game._event('air_patrol', seat, f'{a.name}中队前往{destination}侦察', sector=sector)
        return
    if airborne:
        patrol = next(patrol for patrol in game.conquest.air_patrols if patrol.carrier==c.uid and patrol.ability==key)
        patrol.strike_available = False
    if key in ('secondary', 'asw', 'sonar_ping'):
        eq.cooldowns[key] = reload_turns(auxiliary_weapon(c, key).get('reload_s', TURN_TIME_SECONDS))
    is_air = eq.hangar is not None and key in eq.hangar.actions
    details = {'effect': HULLS[eq.hull]['signature']['effect']} if key == 'signature' else {}
    source_name = c.spec.name
    if is_air:
        details.update(scope='squadron', squadron=a.group, effect=a.effect)
        source_name += ' · '+eq.hangar.groups[a.group]['aircraft']
    game._event('ability', seat, f'{source_name} 发动{a.name}', card=c.uid, key=key, ability=key,
                target=target or c.uid, **details)
    if is_air:
        eq.hangar.activate(game, seat, c, key, unit)
    elif key == 'torpedo_switch':
        battery = eq.torpedo_battery
        battery.ammo_index = 1 - battery.ammo_index
        battery.switch_remaining_turns = battery.switch_turns
    elif key == 'signature':
        duel_signatures.resolve(game, seat, c, HULLS[eq.hull]['signature'], unit)
    elif key == 'hull_dcp':
        c.mined = eq.pinged = False
        c.burn_turns = c.flood_turns = 0
    elif key == 'hull_fighter':
        eq.air_cover = True
    elif key == 'precision_spotter':
        eq.precision_spotter = True
    elif key == 'combat_instruction':
        _activate_instruction(game, seat, c)
    elif key in instruction_rules.SUPPORT_KEYS:
        _apply_support(game, seat, c, unit, key)
    elif key in native_gear.POOLED_SMOKE:
        eq.smoke_pool -= native_gear.POOLED_SMOKE[key]
        for option in native_gear.POOLED_SMOKE:
            eq.cooldowns[option] = a.interval
        if key == 'pooled_smoke_short':
            _smoke(c, 'short_smoke')
        game.smoke.emit_station(game, seat, c, TURN_TIME_SECONDS * native_gear.POOLED_SMOKE[key], .45)
    elif key == 'auxiliary_support':
        eq.auxiliary_aa = True
        for weapon in ('torpedo', 'asw'):
            if weapon in eq.cooldowns:
                eq.cooldowns[weapon] = max(0, eq.cooldowns[weapon]-1)
    elif key in ('dive', 'periscope'):
        eq.depth = 'deep' if key == 'dive' else 'periscope'
        c.guard = False
    elif key == 'sonar_ping':
        unit.equipment.pinged = True
    elif key == 'asw':
        forecast = weapon_forecast(game,seat,c,key,unit)
        roll = duel_sectors.roll_guaranteed(forecast,game._rng)
        game._hit(seat,1-seat,unit,0 if roll.get('missed') else forecast['damage'],
                  source=c.uid,impact='asw',**roll)
    elif key in ('sub_surveillance', 'hydrophone'):
        for ship in enemy.board:
            if game.sector_battle and (game.conquest.in_reserve(1-seat, ship) or
                    game.conquest.actual_sector(1-seat,ship)!=game.conquest.actual_sector(seat,c)):
                continue
            other = ship.equipment
            if key == 'sub_surveillance' and other.submerged and not other.detected:
                other.detected = True
                game._event('status', seat, f'潜艇监视发现 {ship.spec.name}', card=c.uid, target=ship.uid, key='sub_detected')
            elif key == 'hydrophone' and _hydro_contact(other):
                other.contact = True
                game._event('status', seat, f'水听器获得 {ship.spec.name} 的方位', card=c.uid, target=ship.uid, key='hydrophone_contact')
    elif key in duel_smoke.KINDS:
        game.smoke.emit(game, seat, c, key)
    elif key == 'short_smoke':
        _smoke(c, key)
        game.smoke.emit(game, seat, c, key)
    elif key in ('radar','hydro'):
        native = sensors.profile(c.spec.ship_id, key)
        eq.sensor_ticks[key] = reload_turns(native['duration_s'])
        if key == 'radar' and native['ship_range_km'] < 9:
            eq.radar_flank_index = game._rng.randrange(2)
            eq.radar_flank_target = None
        if key == 'hydro':
            eq.hydro_activation = game.revision
            for ally in sensors.allies_in_hydro(game, seat, c, native['torpedo_range_km']):
                ally.mined = ally.equipment.pinged = False
    elif key == 'torpedo_reload':
        eq.cooldowns['torpedo'] = 0
        eq.reload_spread = True
    elif key in ('gun_reload', 'engine_boost'):
        if key == 'gun_reload':
            eq.reloading = eq.slow_reload = 0
        if not (eq.reloading or eq.slow_reload):
            c.ready = True
        if key == 'engine_boost':
            eq.sprinted = True
            eq.free_reposition = c.combat_profile['speed'] == 'fast' and not p.repositioned
    elif key in ('repair_party', 'specialized_repair', 'pooled_repair'):
        cap = 3 if key == 'specialized_repair' else min(2, eq.repair_pool) if key == 'pooled_repair' else 2
        amount = (recovery.repair_ship(c, native=True) if key != 'pooled_repair' and recovery.has_native_repair(c)
                  else recovery.repair_ship(c, cap=cap))
        if key == 'pooled_repair':
            eq.repair_pool -= amount
        game._event('heal', seat, f'{c.spec.name} 回复 {amount} 耐久', card=c.uid, target=c.uid,
                    target_seat=seat, amount=amount)
    elif key == 'flight':
        forecast = weapon_forecast(game,seat,c,key,unit)
        roll = duel_sectors.roll_guaranteed(forecast,game._rng)
        duel_aa.defend(game, seat, c, key, unit, 'flight')
        if unit:
            if not roll.get('missed'):
                unit.equipment.reveal_smoke()
            unit.equipment.air_cover = False
        game._hit(seat,1-seat,unit,0 if roll.get('missed') else forecast['damage'],
                  source=c.uid,impact='air',**roll)
    elif key == 'secondary':
        forecast = weapon_forecast(game,seat,c,key,unit)
        roll = duel_sectors.roll_guaranteed(forecast,game._rng)
        game._hit(seat,1-seat,unit,0 if roll.get('missed') else forecast['damage'],
                  source=c.uid,impact='secondary',**roll)
        gain_instruction(game, seat, c, 'secondary')
    elif key == 'burst':
        eq.burst = not eq.burst
    elif key == 'weapon_mode':
        eq.alternate_mode = not eq.alternate_mode
    game._sweep()
    auto_instruction(game, seat, c)


def cannon_result(victim, amount, *, defending=False, piercing=False):
    """Return damage and absorbed effects without changing state or consulting a trap."""
    if victim is None:
        return amount, False, False
    short_smoke = defending and victim.equipment.personal_smoke == 'short_smoke'
    if short_smoke:
        amount = max(0, amount - 2)
    armored = amount > 0 and 'armor' in victim.equipment.traits and not piercing
    return amount - int(armored), short_smoke, armored


def apply_cannon_defenses(game, seat, victim, defenses):
    _, short_smoke, armored = defenses
    if short_smoke:
        victim.equipment.smoke = ''
        game._event('status', seat, f'{victim.spec.name} 的短烟减免本次伤害', target=victim.uid, key='short_smoke')
    if armored:
        game._event('trait', seat, f'{victim.spec.name} 的装甲吸收 1 点伤害', target=victim.uid, key='armor')

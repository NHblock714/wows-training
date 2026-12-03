"""Playable cards keyed to the canonical account achievements."""
from dataclasses import dataclass

from . import duel_equipment as equipment, duel_signatures as signatures
from .duel_match import TURN_TIME_SECONDS
from .achievement_ship_rosters import historical_ship_roster
from .career_catalog import ship_edition
from .f1_ratings.achievement_catalog import ACHIEVEMENT_COPY, canonical_achievement_id


RARITY_COLORS = dict(zip(('普通', '罕见', '稀有', '史诗', '传奇', '神话'), '白绿蓝紫金红'))
LEGACY = {'battle_spots': 'watch', 'battle_agro': 'bulwark',
          'destroyer_torpedo_accuracy': 'mines', 'destroyer_elite': 'hero'}


def card_key(achievement_id):
    identifier = canonical_achievement_id(achievement_id)
    return LEGACY.get(identifier, 'achievement_' + identifier) if identifier in ACHIEVEMENT_COPY else None


@dataclass(frozen=True)
class MeritEffect:
    effect: str
    cost: int
    amount: int
    text: str
    gate: str = 'always'
    deployment_discount: int = 0


def _assignments():
    # Each row names the account statistic it translates. Cost and board
    # restrictions belong to the duel; they never enter the unlock predicate.
    rows = (
        # Single-battle records and individual damage/accuracy records.
        ('battle_frags', 'strike', 1, 3, 'always'),
        ('battle_planes', 'screen', 1, 0, 'always'),
        ('battle_xp', 'salvage', 1, 3, 'spent'),
        ('battle_damage', 'strike', 3, 4, 'always'),
        ('battle_scouting', 'reveal', 1, 1, 'always'),
        ('ship_damage_114514', 'strike', 2, 4, 'exact_four'),
        ('main_battery_accuracy', 'suppress', 1, 1, 'always'),
        ('high_tier_low_damage', 'veil', 1, 0, 'always'),
        ('low_account_damage', 'bulkhead', 1, 0, 'always'),
        ('black_storm_damage', 'strike', 3, 4, 'always'),
        ('ship_avg_200k', 'rally', 2, 4, 'always'),
        ('low_tier_avg_100k', 'rally', 0, 1, 'cheap'),
        ('avg_planes_killed', 'fleet_screen', 2, 0, 'always'),

        # Service records use the fleet or ship actually played.
        ('ship_battles', 'rally', 1, 4, 'alone'),
        ('bb_scouting', 'reveal', 1, 2, 'BB'),
        ('carrier_sub_share', 'tutor', 1, 2, 'CV_SS'),
        ('low_tier_share', 'rally', 0, 1, 'cheap'),
        ('tiger_59_trio', 'rally', 1, 2, 'CA'),
        ('submarine_free', 'rally', 1, 2, 'no_sub'),
        ('solo_2k_winrate', 'rally', 1, 3, 'alone'),
        ('roussillon_78', 'rally', 1, 1, 'BB'),
        ('solo_2k', 'salvage', 1, 2, 'alone'),
        ('richthofen_12000', 'airstrike', 2, 4, 'always'),
        ('credit_ship_trio', 'salvage', 1, 2, 'formation'),
        ('numbers_top10', 'blockade', 2, 3, 'formation'),
        ('yodo_100', 'ambush', 2, 0, 'always'),
        ('christopher_colombo', 'rally', 1, 2, 'DD'),
        ('essex_scouting', 'designate', 1, 2, 'CV'),
        ('incomparable_69', 'rally', 1, 2, 'BB'),
        ('german_bb_tech', 'bulkhead', 0, 0, 'BB'),
        ('german_bb_mecklenburg', 'rally', 1, 2, 'BB'),
        ('thunderer_kurfurst', 'rally', 1, 2, 'formation'),
        ('hildebrand_38', 'airstrike', 1, 2, 'always'),

        # Detonation was suffered by the player. Flesh Wound was earned for
        # sinking an enemy after losing one's own ship. They share a loss window.
        ('draws', 'truce', 0, 1, 'always'),
        ('ramming', 'ram', 1, 3, 'always'),
        ('solo_warrior', 'last_stand', 1, 5, 'always'),
        ('devastating_strike', 'strike', 4, 5, 'always'),
        ('historical_detonation', 'tutor', 1, 3, 'loss'),
        ('arson_combo', 'burn', 1, 3, 'always'),
        ('dreadnought_1000', 'mend', 2, 4, 'always'),
        ('die_hard_50', 'ram_survive', 2, 3, 'always'),
        ('sea_star_500', 'salvage', 1, 2, 'spent'),
        ('unsinkable_10', 'mend', 1, 3, 'always'),
        ('flesh_wound_200', 'revenge', 1, 3, 'always'),

        # Collection achievements reward access to hulls from the player's deck.
        ('black_friday', 'tutor', 2, 2, 'formation'),
        ('azur_lane', 'tutor', 2, 2, 'formation'),
        ('alabama_vl', 'tutor', 0, 2, 'BB'),
        ('high_tier_submarines_all', 'tutor', 2, 2, 'SS'),
        ('high_tier_carriers_all_40', 'tutor', 2, 2, 'CV'),
        ('superships_all_80', 'tutor', 3, 3, 'formation'),
        ('premium_1', 'tutor', 1, 1, 'always'),
        ('premium_10', 'tutor', 0, 1, 'always'),
        ('premium_10_pct', 'tutor', 1, 1, 'always'),
        ('premium_25_pct', 'tutor', 0, 1, 'always'),
        ('premium_50_pct', 'tutor', 1, 2, 'always'),
        ('premium_75_pct', 'tutor', 2, 2, 'always'),
        ('premium_90_pct', 'tutor', 2, 3, 'always'),
        ('premium_all', 'tutor', 3, 4, 'always'),
        ('steel_1', 'tutor', 1, 1, 'always'),
        ('steel_5', 'tutor', 0, 1, 'always'),
        ('steel_10', 'tutor', 1, 2, 'always'),
        ('steel_15', 'tutor', 2, 2, 'always'),
        ('steel_20', 'tutor', 2, 3, 'always'),

        # The account-age ladder pays out as the match ages.
        ('account_age_2', 'salvage', 1, 1, 'always'),
        ('account_age_4', 'salvage', 0, 1, 'turn_2'),
        ('account_age_6', 'salvage', 2, 2, 'turn_3'),
        ('account_age_8', 'salvage', 1, 2, 'turn_4'),
        ('account_age_10', 'salvage', 2, 3, 'turn_5'),
    )
    ships = {'DD': '驱逐舰', 'CA': '巡洋舰', 'BB': '战列舰', 'CV': '航空母舰', 'SS': '潜艇'}
    clauses = {
        'always': '', 'formation': '己方场上至少有两艘舰船时，',
        'alone': '己方场上只有一艘舰船时，', 'no_sub': '己方场上没有潜艇时，',
        'spent': '己方场上有舰船在本回合主动攻击过时，',
        'CV_SS': '己方场上有航空母舰或潜艇时，',
        'loss': '自上个己方回合开始以来有友舰沉没时，',
        **{f'turn_{turn}': f'从己方第 {turn} 回合起，' for turn in range(2, 6)},
    }
    rules = {
        'strike': '对一艘{enemy}造成 {n} 点炮击伤害。',
        'screen': '使一艘友舰获得空中掩护。下次受到的航空伤害减少 1 点，并可拦截来袭中队。',
        'fleet_screen': '所有在场友舰各获得一层空中掩护，可拦截来袭中队并抵消下次航空伤害 1 点。已有掩护的舰船保留原有效果。',
        'suppress': '对一艘可见敌舰造成 1 点炮击伤害，并压制其主炮。该舰炮击及反击火力降低 2 点，至其回合结束。',
        'designate': '选择一艘水面敌舰，暂时解除其烟幕遮蔽与静默戒备，并将其雷达锁定至本回合结束。对其造成 {n} 点伤害，并抽 1 张牌。',
        'blockade': '使一艘就绪且本回合尚未主动攻击的友舰本回合火力增加 {n} 点。敌方下回合的例行抽牌推迟至该回合结束。',
        'salvage': '从牌库抽最多 {n} 张牌。',
        'tutor': '从牌库顶往下，将最先找到的至多 {n} 张舰船牌加入手牌。',
        'reveal': '暂时解除一艘未潜航敌舰的烟幕遮蔽，并对其造成 {n} 点炮击伤害。',
        'veil': '为一艘可见且没有烟幕的友舰提供支援烟幕，并解除其旗舰掩护。',
        'bulkhead': '为一艘可见且没有烟幕的友方{ally}施放短发烟幕，使其下次受到的主动攻击伤害减少 2 点。烟幕最迟在下个己方回合开始时消散。',
        'rally': '选择一艘就绪且本回合尚未主动攻击的友方{ally}。该舰本回合火力增加 {n} 点。',
        'airstrike': '对一艘水面的敌舰或已探测的潜望镜深度敌艇造成 {n} 点航空伤害。目标的空中掩护可抵消其中 1 点。',
        'ambush': '标记一艘可见敌舰。该舰下回合首次主动攻击后受到 2 点鱼雷伤害。该回合结束时移除标记，也可用水声搜索或损管清除。',
        'truce': '双方牌库都有可抽的牌时，双方各抽 1 张。若敌方已盖放伏牌，将其原样退回敌方手牌。',
        'ram': '己方从左数第一艘可见的水面舰船冲撞一艘可见水面敌舰。两舰各受到 {n} 点冲撞伤害。',
        'ram_survive': '己方从左数第一艘可见的水面舰船冲撞一艘可见水面敌舰。两舰各受到 {n} 点冲撞伤害。若友舰存活且牌库有牌，抽 1 张牌。',
        'last_stand': '己方场上只剩一艘舰船且敌方有至少两艘时，对一艘可见敌舰造成 {n} 点伤害。',
        'burn': '点燃一艘尚未起火的可见敌舰。该舰在接下来 {n} 个敌方回合结束时各受到 1 点火灾伤害。损管可提前灭火。',
        'mend': '为一艘受损友舰恢复最多 {n} 点耐久。',
        'revenge': '自上个己方回合开始以来有友舰沉没时，对一艘可见敌舰造成 {n} 点伤害。',
    }
    result = {}
    tutor_preferences = {
        'black_friday': '黑五战舰', 'azur_lane': '《碧蓝航线》联动战舰',
        'high_tier_submarines_all': '潜艇', 'high_tier_carriers_all_40': '航空母舰',
        'superships_all_80': '费用至少为 5 的舰船', 'carrier_sub_share': '航空母舰或潜艇',
        'alabama_vl': '战列舰',
    }
    for identifier, effect, cost, amount, gate in rows:
        ally = ships.get(gate, '舰船')
        enemy = '可见敌舰'
        if gate == 'cheap':
            ally = '低费舰船（费用不超过 2）'
        if gate == 'exact_four':
            enemy = '当前耐久恰好为 4 的可见敌舰'
        prefix = clauses.get(gate, '')
        if gate in ships and effect in ('tutor', 'reveal', 'designate'):
            prefix = f'己方场上有{ally}时，'
        rarity = ACHIEVEMENT_COPY[identifier][2]
        discount = 0
        text = prefix + rules[effect].format(n=amount, ally=ally, enemy=enemy)
        if effect == 'tutor':
            preferred = tutor_preferences.get(identifier)
            if identifier.startswith('premium_'):
                preferred = '加值或特种战舰'
            if identifier.startswith('steel_'):
                preferred = '钢铁兑换战舰'
            if preferred:
                text = f'{prefix}从牌库检索至多 {amount} 张舰船牌。优先取{preferred}，不足时按牌库顺序补足。'
            discount = {'史诗': 1, '传奇': 1, '神话': 2}.get(rarity, 0)
            if discount:
                text += f'检索到的每艘舰船下次投入战区少消耗 {discount} 点指挥，最低为 0。'
        if identifier == 'ship_damage_114514':
            text += '若目标沉没，从牌库抽 1 张牌。'
        if identifier == 'christopher_colombo':
            text += '在海图争夺中，若该舰本回合驻守据点，争夺权重额外增加 1。'
        if identifier == 'account_age_10':
            text += '本回合己方在场舰船的消耗品冷却各缩短 1 回合。'
        key = card_key(identifier)
        if key in result:
            raise ValueError(f'成就牌重复赋值 {identifier}')
        result[key] = MeritEffect(effect, cost, amount, text, gate, discount)
    return result


EFFECTS = _assignments()
assert set(EFFECTS) | set(LEGACY.values()) == {card_key(identifier) for identifier in ACHIEVEMENT_COPY}


_CLASSES = ('DD', 'CA', 'BB', 'CV', 'SS')
_OWN_EFFECTS = {'mend', 'supply', 'veil', 'screen', 'rally', 'blockade', 'bulkhead'}
_OFFENSE = {'strike', 'flank', 'strip', 'reveal', 'revenge', 'last_stand'}


def _lost_recently(player):
    return player.last_sink_turn >= player.turns - 1


def _rammer(player, chart=None, seat=None):
    return next((ship for ship in player.board if not ship.equipment.submerged
                 and not ship.equipment.hidden and not (chart and chart.in_reserve(seat, ship))), None)


def _gate_open(gate, player, enemy):
    if gate == 'loss':
        return _lost_recently(player)
    if gate == 'alone':
        return len(player.board) == 1
    if gate == 'outnumbered':
        return len(player.board) < len(enemy.board)
    if gate == 'formation':
        return len(player.board) >= 2
    if gate == 'no_sub':
        return all(ship.spec.ship_class != 'SS' for ship in player.board)
    if gate == 'spent':
        return any(ship.attacked for ship in player.board)
    if gate.startswith('turn_'):
        return player.turns >= int(gate.removeprefix('turn_'))
    return True


def _legal_hulls(rule, card, player, enemy):
    effect = rule.effect
    if effect == 'salvage':
        return [None] if any(player.drawable(candidate) for candidate in player.deck) else []
    if effect == 'truce':
        return [None] if (any(player.drawable(candidate) for candidate in player.deck)
                          and any(enemy.drawable(candidate) for candidate in enemy.deck)) else []
    if effect == 'tutor':
        return [None] if any(ship.spec.kind == 'ship' and player.drawable(ship) for ship in player.deck) else []
    if effect == 'screen':
        return [ship.uid for ship in player.board if not ship.equipment.air_cover]
    if effect == 'fleet_screen':
        return [None] if any(not ship.equipment.air_cover for ship in player.board) else []
    if effect == 'suppress':
        return [ship.uid for ship in enemy.board if not ship.equipment.hidden and not ship.suppressed]
    if effect == 'designate':
        return [ship.uid for ship in enemy.board if not ship.equipment.submerged]
    if effect in ('rally', 'blockade'):
        return [ship.uid for ship in player.board if equipment.can_attack(ship) and not ship.attacked
                and not ship.merit_bonus]
    if effect == 'reveal':
        return [ship.uid for ship in enemy.board if not ship.equipment.submerged and ship.equipment.physical_smoke]
    if effect in ('ambush', 'strip'):
        legal = signatures.targets(dict(effect=effect, condition='always'), card, player, enemy)
        return [ship.uid for ship in enemy.board if ship.uid in legal and not ship.equipment.hidden]
    if effect == 'veil':
        return [ship.uid for ship in player.board if not ship.equipment.hidden and not ship.equipment.smoke]
    if effect == 'bulkhead':
        return [ship.uid for ship in player.board if not ship.equipment.hidden and not ship.equipment.smoke]
    if effect in ('ram', 'ram_survive'):
        return [ship.uid for ship in enemy.board if not ship.equipment.hidden and not ship.equipment.submerged
                ] if _rammer(player) else []
    if effect == 'last_stand' and (len(player.board) != 1 or len(enemy.board) < 2):
        return []
    if effect == 'revenge' and not _lost_recently(player):
        return []
    if effect == 'airstrike':
        return [ship.uid for ship in enemy.board if ship.equipment.air_target]
    if effect in ('revenge', 'last_stand', 'burn'):
        return [ship.uid for ship in enemy.board if not ship.equipment.hidden
                and (effect != 'burn' or not ship.burn_turns)]
    return signatures.targets(dict(effect=effect, condition='exposed' if effect == 'flank' else 'always'),
                              card, player, enemy)


def targets(rule, card, player, enemy):
    gate = rule.gate
    if not _gate_open(gate, player, enemy):
        return []
    possible = _legal_hulls(rule, card, player, enemy)
    if gate in _CLASSES:
        matches = {ship.uid for ship in player.board if ship.spec.ship_class == gate}
        if rule.effect in _OWN_EFFECTS and rule.effect != 'supply':
            return [uid for uid in possible if uid in matches]
        return possible if matches else []
    if gate == 'CV_SS':
        return possible if any(ship.spec.ship_class in ('CV', 'SS') for ship in player.board) else []
    if gate == 'cheap':
        matches = {ship.uid for ship in player.board if ship.spec.cost <= 2}
        return [uid for uid in possible if uid in matches or uid is None and matches]
    if gate == 'exact_four':
        matches = {ship.uid for ship in enemy.board if ship.hp == 4}
        return [uid for uid in possible if uid in matches]
    return possible


def _tutor_order(deck, identifier):
    """Prefer hulls that match the earned collection, then preserve deck order."""
    hulls = [hull for hull in reversed(deck) if hull.spec.kind == 'ship']
    if identifier in ('black_friday', 'azur_lane'):
        return sorted(hulls, key=lambda hull: ship_edition(hull.spec.ship_id) != identifier)
    if identifier.startswith(('premium_', 'steel_')):
        family = 'premium_special' if identifier.startswith('premium_') else 'steel'
        known_ids = historical_ship_roster(family, 'asia').ship_ids
        return sorted(hulls, key=lambda hull: str(hull.spec.ship_id) not in known_ids)
    if identifier == 'superships_all_80':
        return sorted(hulls, key=lambda hull: hull.spec.cost < 5)
    classes = {
        'high_tier_submarines_all': ('SS',), 'high_tier_carriers_all_40': ('CV',),
        'carrier_sub_share': ('CV', 'SS'), 'alabama_vl': ('BB',),
    }.get(identifier)
    return sorted(hulls, key=lambda hull: hull.spec.ship_class not in classes) if classes else hulls


def resolve(rule, game, seat, card, target):
    player, enemy = game._players[seat], game._players[1-seat]
    effect = rule.effect
    if effect == 'salvage':
        for _ in range(min(rule.amount, len(player.deck))):
            game._draw(seat)
        if card.spec.achievement_id == 'account_age_10':
            for ship in player.board:
                equipment.reduce_consumable_cooldowns(ship.equipment)
        return
    if effect == 'truce':
        game._draw(seat)
        game._draw(1-seat)
        if enemy.trap is not None:
            enemy.hand.append(enemy.trap)
            enemy.trap = None
        return
    if effect == 'tutor':
        found = _tutor_order(player.deck, card.spec.achievement_id)
        taken = 0
        for hull in found:
            if player.drawable(hull):
                player.receive_draw(hull)
                hull.deployment_discount = rule.deployment_discount
                taken += 1
                if taken >= rule.amount:
                    break
        return
    own = effect in _OWN_EFFECTS
    ships = player.board if own else enemy.board
    ship = next((ship for ship in ships if ship.uid == target), None)
    if effect == 'screen':
        ship.equipment.air_cover = True
    elif effect == 'fleet_screen':
        for ally in player.board:
            ally.equipment.air_cover = True
    elif effect == 'suppress':
        ship.suppressed = True
        game._hit(seat, 1-seat, ship, rule.amount, source=card.uid, impact='cannon')
    elif effect == 'designate':
        ship.equipment.reveal_smoke()
        ship.equipment.initiative_prepared = False
        ship.equipment.radar_locked = True
        game._hit(seat, 1-seat, ship, rule.amount, source=card.uid, impact='cannon')
        if player.deck:
            game._draw(seat)
    elif effect == 'bulkhead':
        ship.equipment.smoke = 'short_smoke'
        game.smoke.emit_station(game, seat, ship, TURN_TIME_SECONDS, .45, hold_first_tick=True)
    elif effect in ('rally', 'blockade'):
        ship.merit_bonus = rule.amount
        if card.spec.achievement_id == 'christopher_colombo' and game.conquest is not None:
            ship.contest_bonus = True
        if effect == 'blockade':
            enemy.supply_delayed = True
    elif effect == 'burn':
        ship.burn_turns = rule.amount
    elif effect == 'airstrike':
        damage = max(0, rule.amount - int(ship.equipment.air_cover))
        ship.equipment.air_cover = False
        game._hit(seat, 1-seat, ship, damage, source=card.uid, impact='air')
    elif effect in ('ram', 'ram_survive'):
        rammer = _rammer(player, game.conquest, seat)
        game._hit(seat, 1-seat, ship, rule.amount, source=rammer.uid)
        game._hit(seat, seat, rammer, rule.amount, source=ship.uid)
        if effect == 'ram_survive' and rammer.hp and player.deck:
            game._draw(seat)
    elif effect in _OFFENSE:
        if effect == 'strip':
            ship.guard = False
        if effect == 'reveal':
            ship.equipment.reveal_smoke()
        game._hit(seat, 1-seat, ship, rule.amount, source=card.uid, impact='cannon')
        if card.spec.achievement_id == 'ship_damage_114514' and not ship.hp and player.deck:
            game._draw(seat)
    else:
        signatures.resolve(game, seat, card, dict(effect=effect, amount=rule.amount), ship)

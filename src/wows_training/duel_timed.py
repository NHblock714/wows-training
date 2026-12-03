"""Turn-based spending for native consumables with a shared time reserve."""
from .duel_combat_metadata import COMBAT_PROFILES
from .duel_match import TURN_TIME_SECONDS
from .duel_repair_metadata import TIMED_PROFILES


WINDOW_SECONDS = TURN_TIME_SECONDS
GEAR = {
    'timed_heal': ('计时维修小组', f'整备时启用，每次按 {WINDOW_SECONDS} 秒的维修窗口在己方回合末结算，最低持续一回合。'),
    'timed_boost': ('计时引擎增压', '回合准备时开关。启用后本回合可免费换位一次，前线转点或返港少花 1 指挥，最低免费。增压期间不能掩护或贡献争点权重。'),
    'timed_smoke': ('计时烟幕', '在当前舰位布放固定烟幕，换入的舰船也可借烟隐蔽。布烟舰下次遭到主动炮击时减伤 2 点。'),
    'timed_spotter': ('计时观测机', '回合准备时开关。启用后可对更远舰位发起炮击，按原舰观测效果修正。'),
    'timed_gun_reload': ('计时主炮装填助推', '回合准备时开关。启用后本回合首次主动炮击完成时可再就绪一次。'),
}
_REPLACED = {
    'timed_heal': {'repair_party', 'specialized_repair', 'pooled_repair'},
    'timed_boost': {'engine_boost'},
    'timed_smoke': {'smoke', 'fuel_smoke', 'creeping_smoke', 'short_smoke', 'pooled_smoke_short', 'pooled_smoke_long'},
    'timed_spotter': {'precision_spotter'},
    'timed_gun_reload': {'gun_reload'},
}


def profile(ship_id):
    return TIMED_PROFILES.get(str(ship_id), {})


def apply_kit(abilities, ship_id):
    pools = profile(ship_id)
    if not pools:
        return abilities
    replaced = set().union(*(_REPLACED[key] for key in pools))
    return tuple(key for key in abilities if key not in replaced) + tuple(pools)


def armed(gear, key):
    return key in getattr(gear, 'timed_enabled', ()) and gear.timed_remaining.get(key, 0) > 0


def boosted(card):
    return card.equipment.sprinted or armed(card.equipment, 'timed_boost')


def withdraw_cost(card):
    """Command cost for leaving a frontline berth, including returning to reserve."""
    speed = card.combat_profile['speed_knots']
    if speed is None:
        return 0
    return max(0, int(speed < 40) + int(speed < 27) - int(boosted(card)))


def scouting_range(card, *, preparation):
    native = profile(card.spec.ship_id).get('timed_spotter')
    if not native:
        return None
    base = COMBAT_PROFILES.get(str(card.spec.ship_id), {}).get('main_range_km')
    if base is None:
        return None
    active = card.equipment.timed_scout or (preparation and armed(card.equipment, 'timed_spotter'))
    return base * (native.get('range_factor', 1.2) if active else 1)


def view(gear, ship_id, key):
    native = profile(ship_id)[key]
    effective = {'timed_heal': bool(gear.timed_heal_seconds), 'timed_boost': gear.sprinted,
                 'timed_smoke': gear.personal_smoke == 'short_smoke', 'timed_spotter': gear.timed_scout,
                 'timed_gun_reload': gear.timed_repeat_shot}
    active = armed(gear, key)
    return dict(timed=True, timed_active=active, timed_effective=effective[key],
                timed_minimum_locked=active and key in gear.timed_minimum_locked, duration_remaining=gear.timed_remaining[key],
                duration_max=native['capacity_s'], duration_unit='seconds', duration_slice=WINDOW_SECONDS)


def toggle(game, seat, card, key):
    gear = card.equipment
    if key in gear.timed_enabled:
        gear.timed_enabled.remove(key)
        state = '关闭'
        phase = 'disabled'
    else:
        gear.timed_enabled.add(key)
        gear.timed_minimum_locked.add(key)
        state = '启用'
        phase = 'enabled'
    game._event('status', seat, f'{card.spec.name} {state}{GEAR[key][0]}', card=card.uid, key=key,
                timed_phase=phase)


def commit_window(game, seat, player):
    for card in player.board:
        gear = card.equipment
        for key in GEAR:
            if not armed(gear, key) or gear.submerged:
                continue
            seconds = min(WINDOW_SECONDS, gear.timed_remaining[key])
            gear.timed_remaining[key] -= seconds
            if not gear.timed_remaining[key]:
                gear.timed_enabled.remove(key)
            if key == 'timed_heal':
                gear.timed_heal_seconds = WINDOW_SECONDS
            elif key == 'timed_boost':
                gear.sprinted = True
                gear.free_reposition = not player.repositioned
            elif key == 'timed_smoke':
                gear.smoke = 'short_smoke'
                native = profile(card.spec.ship_id)[key]
                game.smoke.emit_station(game, seat, card, WINDOW_SECONDS,
                                        round(native['native_effects']['radius'] * .03, 3), hold_first_tick=True)
            elif key == 'timed_spotter':
                gear.timed_scout = True
            elif key == 'timed_gun_reload':
                gear.timed_repeat_shot = True
            game._event('status', seat, f'{card.spec.name} 的{GEAR[key][0]}生效一回合，使用 {seconds:g} 秒存量',
                        card=card.uid, key=key, timed_phase='applied', duration_effect=WINDOW_SECONDS,
                        duration_spent=seconds, duration_remaining=gear.timed_remaining[key])


def finish_window(game, seat, card):
    from .duel_recovery import repair_ship

    gear = card.equipment
    seconds, gear.timed_heal_seconds = gear.timed_heal_seconds, 0
    gear.timed_scout = gear.timed_repeat_shot = False
    if seconds and card.hp > 0:
        recovered = repair_ship(card, native=True, seconds=seconds)
        if recovered:
            game._event('heal', seat, f'{card.spec.name} 的计时维修小组恢复 {recovered} 点耐久',
                        card=card.uid, target=card.uid, target_seat=seat, amount=recovered, key='timed_heal')


def after_attack(card):
    gear = card.equipment
    if gear.timed_repeat_shot:
        gear.timed_repeat_shot = False
        gear.reloading = 0
        card.ready = not gear.slow_reload

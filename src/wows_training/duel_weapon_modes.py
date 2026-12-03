"""Select the fitted shell, range and card reload trade-off for native gun modes."""
import json
from pathlib import Path
from .duel_combat_metadata import COMBAT_PROFILES
from .duel_match import TURN_TIME_SECONDS, max_lane_gap, reload_turns
from . import duel_timed


WEAPON_MODE_PROFILES = json.loads(Path(__file__).with_name('duel_weapon_mode_metadata.json').read_text(encoding='utf8'))['ships']


def profile(ship_id):
    return WEAPON_MODE_PROFILES.get(str(ship_id))


def active(card):
    mode = profile(card.spec.ship_id)
    return mode if mode and (card.equipment.burst if mode['shots_count'] > 1 else card.equipment.alternate_mode) else None


def limited_stock(mode):
    if not mode:
        return 0
    return max((ammo['stock_count'] for options in mode['alternate_ammo'].values() for ammo in options
                if ammo['stock_count'] > 0), default=0)


def shell_for(card, shell, baseline):
    mode = active(card)
    if mode and shell in mode['alternate_ammo']:
        options = mode['alternate_ammo'][shell]
        amount = mode['main_barrels'] * mode['shots_count']
        enhanced = next((ammo for ammo in options if ammo['stock_count'] > 0
                         and card.equipment.special_mode_ammo >= amount), None)
        return enhanced or next((ammo for ammo in options if ammo['stock_count'] < 0), baseline)
    return baseline


def gun_range(card, *, preparation=False):
    mode = active(card)
    base = COMBAT_PROFILES.get(str(card.spec.ship_id), {}).get('main_range_km')
    effective = duel_timed.scouting_range(card, preparation=preparation) or base
    if effective is not None and card.equipment.precision_spotter:
        from .duel_native_gear import PRECISION_SPOTTER
        effective *= PRECISION_SPOTTER['range_factor']
    if effective is not None and mode:
        effective *= mode['range_factor']
    return effective


def gun_reload(card):
    mode = active(card)
    if mode:
        return mode['full_reload_s'] if mode['shots_count'] > 1 else mode['reload_s']
    return card.combat_profile['reload_s']


def begin_reload(card):
    card.equipment.reloading = reload_turns(gun_reload(card) or TURN_TIME_SECONDS)


def makes_followup(card, turn):
    mode = active(card)
    if card.equipment.mode_followup_block == turn or (mode and mode['shots_count'] > 1):
        return False
    if mode:
        return mode['reload_s'] <= 5 and mode['reload_s'] <= 1.1 * mode['normal_reload_s']
    return card.combat_profile['reload'] == 'rapid'


def after_fire(card, shell, turn):
    mode = active(card)
    if not mode:
        return
    used = shell_for(card, shell, {})
    if used.get('stock_count', -1) > 0:
        card.equipment.special_mode_ammo -= mode['main_barrels'] * mode['shots_count']
    if mode['shots_count'] > 1:
        return
    if mode['reload_s'] > 1.1 * mode['normal_reload_s']:
        card.equipment.mode_followup_block = turn + 1


def damage_bonus(ammo):
    factor = ammo.get('alpha_factor', 1)
    return 1 if factor >= 1.08 else -1 if factor <= .92 else 0


def fire_requires_followup(ammo):
    return ammo.get('fire_chance_factor', 1) < .75


def description(mode):
    text = f'按 F 切换普通弹或改进弹。改进模式原舰装填 {mode["reload_s"]:g} 秒。'
    if mode['range_factor'] < 1:
        gap = max_lane_gap(mode['range_km'])
        reach = f'最多可跨 {gap} 个舰位' if gap else '只可炮击正对的舰位'
        text += f'射程 {mode["range_km"]:.2f} 公里，{reach}。'
    if mode['reload_s'] > 1.1 * mode['normal_reload_s']:
        text += '改进弹无法获得下一轮的持续射击加成。'
    elif mode['reload_s'] <= 5 < mode['normal_reload_s']:
        text += '改进模式可触发持续射击。'
    if any(fire_requires_followup(ammo) for ammo in mode['alternate_ammo'].get('HE', ())):
        text += '改进 HE 的起火率较低，牌桌上须触发持续射击才可点燃目标。'
    return text


def view(mode):
    keys = ('normal_shell_types', 'alternate_shell_types', 'range_factor', 'range_km', 'base_range_km',
            'dispersion_factor', 'reload_s', 'normal_reload_s', 'shots_count', 'shot_interval_s', 'full_reload_s')
    return {key: mode[key] for key in keys}

"""Public ship AA ratings and deterministic attrition of an attacking flight."""
import json
from pathlib import Path


EXPOSURE_LIMIT = 4


def _ratings():
    records = json.loads(Path(__file__).with_name('duel_aa_metadata.json').read_text(encoding='utf8'))
    result = {}
    for sid, row in records['ships'].items():
        auras = row['auras']
        index = round(sum(a['damage'] * a['accuracy'] for a in auras), 2)
        grade = None
        if row['status'] == 'fitted':
            grade = 1 + sum(index >= threshold for threshold in (65, 135, 195))
        elif row['status'] == 'none':
            grade = 0
        result[sid] = dict(aa=grade, aa_native_index=index if grade is not None else None,
                           aa_range_km=max((a['range_m'] for a in auras),default=0)/1000 if grade is not None else None)
    return result


RATINGS = _ratings()


def effective_strength(target):
    strength = RATINGS[target.spec.ship_id]['aa']
    if strength and target.equipment.auxiliary_aa:
        return min(EXPOSURE_LIMIT, strength + 1)
    return strength


def defend(game, seat, launcher, ability, target, group):
    if target is None:
        return
    strength = effective_strength(target)
    target.equipment.auxiliary_aa = False
    if not strength:
        return
    gear = launcher.equipment
    accrued = gear.aa_exposure.get(ability, 0) + strength
    gear.aa_exposure[ability] = accrued % EXPOSURE_LIMIT
    lost = 0
    deferred = False
    if accrued >= EXPOSURE_LIMIT:
        if gear.charges[ability] > 0:
            gear.charges[ability] -= 1
            lost = 1
            if ability == 'flight':
                # Hybrid sorties have a finite lifetime stock. This loss ties up
                # its reserve aircraft for one extra turn, then returns that use.
                gear.cooldowns[ability] += 1
                gear.hybrid_refit = gear.cooldowns[ability]
        elif gear.hangar is not None:
            gear.aa_recovery_debt.add(ability)
            deferred = True
    effect = '，出击方损失 1 战备' if lost else '，推迟下一次战备补充' if deferred else ''
    game._event('aa_fire',1-seat,f'{target.spec.name} 防空 {strength}，中队暴露 {accrued-strength} → '
                f'{gear.aa_exposure[ability]}/{EXPOSURE_LIMIT}{effect}',
                key='aa_fire', card=target.uid, target=launcher.uid, target_seat=seat, aa=strength,
                squadron=group, readiness_loss=lost, recovery_delayed=deferred,
                exposure=gear.aa_exposure[ability], exposure_limit=EXPOSURE_LIMIT)

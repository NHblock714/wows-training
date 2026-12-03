"""Resolve the card-game contract printed on each canonical hull's signature."""

from . import duel_recovery as recovery

def qualifies(condition, card, player, enemy):
    allies = player.board
    if condition == 'always':
        return True
    if condition == 'air_smoke':
        return card.equipment.hangar is not None and card.equipment.hangar.smoke_laid
    if condition == 'alone':
        return len(allies) == 1
    if condition == 'formation':
        return len(allies) >= 2
    if condition == 'outnumbered':
        return len(enemy.board) > len(allies)
    if condition == 'wounded':
        return card.hp < card.spec.hp
    if condition == 'fresh':
        return card.hp == card.spec.hp
    if condition == 'exposed':
        return not any(ship.guard for ship in enemy.board)
    if condition == 'screen':
        return any(ship.guard for ship in enemy.board)
    if condition == 'reserve':
        return enemy.reserve > 0
    if condition == 'hidden':
        return any(ship.equipment.physical_smoke and not ship.equipment.submerged for ship in enemy.board)
    if condition == 'spent':
        return card.attacked
    if condition == 'vanguard':
        return card is allies[0]
    if condition == 'rear':
        return card is allies[-1]
    raise ValueError(f'未知的专属技发动条件 {condition}')


def _spent_gear(card):
    equipment = card.equipment
    return next((key for key, left in equipment.charges.items()
                 if _hull_gear(equipment, key) and not equipment.reusable(key)
                 and left < equipment.definition(key).charges), None)


def _hull_gear(equipment, key):
    return key != 'signature' and (not equipment.hangar or key not in equipment.hangar.actions)


def targets(signature, card, player, enemy):
    if not qualifies(signature['condition'], card, player, enemy):
        return []
    effect = signature['effect']
    if effect == 'strike':
        return [target.uid for target in enemy.board if not target.equipment.hidden]
    if effect == 'flank':
        return ['flagship']
    if effect == 'mend':
        return [target.uid for target in player.board if target.hp < target.spec.hp]
    if effect == 'supply':
        return [None] if 0 < player.hp < player.max_hp else []
    if effect == 'salvage':
        return [None]
    if effect == 'reveal':
        return [target.uid for target in enemy.board if target.equipment.physical_smoke and not target.equipment.submerged]
    if effect == 'screening':
        return [target.uid for target in player.board if not target.equipment.hydro]
    if effect == 'ambush':
        return [target.uid for target in enemy.board if not target.mined]
    if effect == 'boost':
        return [None]
    if effect == 'disrupt':
        return [target.uid for target in enemy.board if not target.equipment.hidden and
                any(_hull_gear(target.equipment, key) and (n > 0 or target.equipment.reusable(key))
                    and target.equipment.cooldowns[key] < 2
                    for key, n in target.equipment.charges.items())]
    if effect == 'veil':
        return [target.uid for target in player.board if not target.equipment.hidden]
    if effect == 'resupply':
        return [None] if _spent_gear(card) is not None else []
    if effect == 'strip':
        return [target.uid for target in enemy.board if target.guard]
    raise ValueError(f'未知的专属技效果 {effect}')


def resolve(game, seat, card, signature, target):
    """Called after the cost, charge and target were accepted by the authoritative engine."""
    player = game._players[seat]
    effect, amount = signature['effect'], signature['amount']
    if effect in ('strike', 'reveal', 'strip', 'flank'):
        if effect == 'reveal':
            target.equipment.reveal_smoke()
        elif effect == 'strip':
            target.guard = False
        game._hit(seat, 1-seat, target, amount, source=card.uid)
    elif effect in ('mend', 'supply'):
        if effect == 'supply':
            restored = min(amount, player.max_hp-player.hp)
            player.hp += restored
        else:
            restored = recovery.repair_ship(target, cap=amount)
        game._event('heal', seat, f"回复 {restored} 耐久", card=card.uid,
                    target=target.uid if target else 'flagship', target_seat=seat, amount=restored)
    elif effect == 'salvage':
        game._draw(seat)
    elif effect == 'screening':
        target.equipment.hydro = True
    elif effect == 'ambush':
        target.mined = True
    elif effect == 'boost':
        card.equipment.signature_attack = amount
    elif effect == 'disrupt':
        for key in target.equipment.cooldowns:
            if _hull_gear(target.equipment, key):
                target.equipment.cooldowns[key] = max(2, target.equipment.cooldowns[key])
    elif effect == 'veil':
        target.equipment.smoke = 'smoke'
        target.guard = False
    elif effect == 'resupply':
        card.equipment.charges[_spent_gear(card)] += 1

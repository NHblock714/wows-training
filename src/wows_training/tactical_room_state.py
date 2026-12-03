"""Three-way merging of validated tactical-board revisions."""
from __future__ import annotations

from dataclasses import dataclass

from .tactical_board_document import TacticalBoardDocument


class RoomConflict(ValueError):
    """The proposal no longer applies to the authoritative room revision."""


@dataclass(frozen=True)
class _EntriesDelta:
    key: str
    before_order: tuple[str, ...]
    after_order: tuple[str, ...]
    changes: dict


def _entries_delta(before, after, key):
    old = {entry[key]: entry for entry in before}
    new = {entry[key]: entry for entry in after}
    changes = {identifier: (old.get(identifier), new.get(identifier))
               for identifier in old.keys() | new.keys() if old.get(identifier) != new.get(identifier)}
    return _EntriesDelta(key, tuple(old), tuple(new), changes)


@dataclass(frozen=True)
class BoardDelta:
    """In-process change set produced from two complete board snapshots."""

    map_identity: tuple
    layout: tuple | None
    items: _EntriesDelta
    ships: _EntriesDelta
    smokes: _EntriesDelta


def board_delta(before, after):
    """Validate the basis and proposal and record expected values for edited keys."""
    basis = TacticalBoardDocument.from_snapshot(before)
    proposed = TacticalBoardDocument.from_snapshot(after)
    if basis.map_identity != proposed.map_identity:
        raise RoomConflict('无法更换协作房间的地图资料')
    layout = None if basis.layout_id == proposed.layout_id else (basis.layout_id, proposed.layout_id)
    old, new = basis.snapshot(), proposed.snapshot()
    return BoardDelta(
        basis.map_identity, layout, _entries_delta(old['items'], new['items'], 'id'),
        _entries_delta(old['animation']['ships'], new['animation']['ships'], 'ship_id'),
        _entries_delta(old['animation']['smokes'], new['animation']['smokes'], 'smoke_id'),
    )


def _merge_entries(current, delta):
    entries = {entry[delta.key]: entry for entry in current}
    for identifier, (before, after) in delta.changes.items():
        if entries.get(identifier) != before:
            raise RoomConflict(f'房间内的图元或动画 {identifier} 已被其他编辑修改')
        if after is None:
            del entries[identifier]
        else:
            entries[identifier] = after

    previous_ids = set(delta.before_order)
    proposed_ids = set(delta.after_order)
    retained = previous_ids & proposed_ids & entries.keys()
    before_order = [key for key in delta.before_order if key in retained]
    after_order = [key for key in delta.after_order if key in retained]
    order = [entry[delta.key] for entry in current if entry[delta.key] in entries]
    if before_order != after_order:
        if [key for key in order if key in retained] != before_order:
            raise RoomConflict('房间内的图元或动画顺序已被其他编辑修改')
        ordered = iter(after_order)
        order = [next(ordered) if key in retained else key for key in order]

    # Insert each new run before its next surviving anchor. Independent additions
    # already accepted by the room retain their relative order.
    pending = []
    insert_before = {}
    for identifier in delta.after_order:
        if identifier not in previous_ids:
            pending.append(identifier)
        elif identifier in retained and pending:
            insert_before[identifier] = pending
            pending = []
    merged = []
    for identifier in order:
        merged.extend(entries[key] for key in insert_before.get(identifier, ()))
        merged.append(entries[identifier])
    merged.extend(entries[key] for key in pending)
    return merged


def apply_board_delta(current, delta):
    """Return an independent v2 board or atomically reject the entire proposal."""
    document = TacticalBoardDocument.from_snapshot(current)
    if document.map_identity != delta.map_identity:
        raise RoomConflict('房间当前地图与编辑所用地图不一致')
    merged = document.snapshot()
    if delta.layout is not None:
        before, after = delta.layout
        if document.layout_id != before:
            raise RoomConflict('房间内的地图布局已被其他编辑修改')
        merged['map']['layout_id'] = after
    merged['items'] = _merge_entries(merged['items'], delta.items)
    merged['animation']['ships'] = _merge_entries(merged['animation']['ships'], delta.ships)
    merged['animation']['smokes'] = _merge_entries(merged['animation']['smokes'], delta.smokes)
    # Independently valid proposals may combine into a dangling anchor, invalid
    # waypoint schedule, or a board exceeding its storage limits.
    try:
        return TacticalBoardDocument.from_snapshot(merged).snapshot()
    except ValueError as error:
        raise RoomConflict(f'房间编辑合并后无效：{error}') from error

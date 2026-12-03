"""Pinned Repair Party and timed consumable evidence indexed by exact hull ID."""
import json
from pathlib import Path


REPAIR_PROFILES = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf8'))['ships']


TIMED_PROFILES = {}
for ship_id, profile in REPAIR_PROFILES.items():
    abilities = {}
    for option in profile['timed']:
        if key := option['runtime_key']:
            abilities.setdefault(key, option)
    if abilities:
        TIMED_PROFILES[ship_id] = abilities

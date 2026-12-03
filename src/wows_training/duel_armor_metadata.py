"""Native armor evidence and labelled ammo penetration estimates by exact hull ID."""
import json
from pathlib import Path


ARMOR_PROFILES = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf8'))['ships']

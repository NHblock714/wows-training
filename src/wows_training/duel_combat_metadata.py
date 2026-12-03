"""Pinned base movement and main-battery characteristics, keyed by exact hull ID."""
import json
from pathlib import Path


COMBAT_PROFILES = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf8'))['ships']

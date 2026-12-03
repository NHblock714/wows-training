"""Pinned main-gun shell profiles for the card duel, indexed by exact hull ID."""
import json
from pathlib import Path


SHELL_PROFILES = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf8'))['ships']

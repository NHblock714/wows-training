"""Native special-gear mappings for the bundled ASIA client profiles."""
from .duel_instruction_rules import INSTRUCTIONS
from .duel_weapon_modes import WEAPON_MODE_PROFILES

# SwitchableModeArtilleryModule entries with multiple native active salvos.
# Single-shot alternate weapons have different ammunition/ranges, not burst fire.
BURSTS = {mode['ship_index']: mode for mode in WEAPON_MODE_PROFILES.values() if mode['shots_count'] > 1}
PRECISION_SPOTTER = dict(variant='JAP_BC_10', uses=5, working_s=65, cooldown_s=120,
                         range_factor=1.1, dispersion_factor=.8)
LAFFEY = 'PASD710'
SMOKE_POOL = 4
POOLED_SMOKE = {'pooled_smoke_short': 1, 'pooled_smoke_long': 2}

"""Generated material swatches shared by the desktop shell and chart panels."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QDir
from PySide6.QtGui import QImage

from .native_ui_assets import default_ui_root


_KEYS = frozenset((
    'chart-linen', 'ink-cloth', 'brushed-nickel',
    'achievement-common', 'achievement-uncommon', 'achievement-rare',
    'achievement-epic', 'achievement-legendary', 'achievement-mythic', 'folio-paper', 'vintage-folio',
))
_FOLIO_ROOT = Path(__file__).with_name('duel_web') / 'card_plates'


@lru_cache(maxsize=len(_KEYS))
def ui_material(key):
    if key not in _KEYS:
        return QImage()
    root = _FOLIO_ROOT if key in ('folio-paper', 'vintage-folio') else default_ui_root() / 'materials'
    return QImage(str(root / (key + '.webp')))


def material_uri(key):
    if ui_material(key).isNull():
        return ''
    QDir.setSearchPaths('harbormaterial', [str(default_ui_root() / 'materials'), str(_FOLIO_ROOT)])
    return 'harbormaterial:' + key + '.webp'

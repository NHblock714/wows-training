"""A fixed-size public insignia tile for two-seat duels."""
from base64 import b64decode, b64encode
from binascii import Error
from functools import lru_cache

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from .dog_tag_visual import dog_tag_image, paint_dog_tag


SIDE = 64
_SIZE = SIDE * SIDE * 4
TILE_LENGTH = 4 * ((_SIZE + 2) // 3)


def local_avatar(png):
    source = dog_tag_image(png)
    if source.isNull():
        return ''
    tile = QImage(SIDE, SIDE, QImage.Format.Format_RGBA8888)
    tile.fill(Qt.GlobalColor.transparent)
    with QPainter(tile) as painter:
        paint_dog_tag(painter, QRectF(tile.rect()), source)
    return b64encode(tile.constBits()).decode('ascii')


def accepted_avatar(value):
    if not isinstance(value, str) or len(value) != TILE_LENGTH:
        return ''
    try:
        return value if len(b64decode(value, validate=True)) == _SIZE else ''
    except (ValueError, Error):
        return ''


@lru_cache(maxsize=8)
def avatar_url(tile):
    if not accepted_avatar(tile):
        return ''
    pixels = b64decode(tile)
    image = QImage(pixels, SIDE, SIDE, SIDE * 4, QImage.Format.Format_RGBA8888)
    out = QBuffer()
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(out, 'PNG'):
        return ''
    return 'data:image/png;base64,' + bytes(out.data().toBase64()).decode('ascii')

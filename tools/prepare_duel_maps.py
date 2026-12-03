"""Export the same registered, north-up map artwork used to verify replay objectives."""
from pathlib import Path
import sys

from PySide6.QtGui import QImage, QPainter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from wows_training.duel_conquest import conquest_pool
from wows_training.tactical_map_catalog import read_map_art


def main():
    output = ROOT/'src/wows_training/desktop/duel_web/maps'
    output.mkdir(exist_ok=True)
    for key in sorted(conquest_pool()):
        water, shore = (QImage.fromData(data, 'PNG') for data in read_map_art(key))
        if water.isNull() or shore.isNull():
            raise ValueError(f'Invalid native chart: {key}')
        composite = water.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        with QPainter(composite) as painter:
            painter.drawImage(composite.rect(), shore)
        if not composite.save(str(output/(key+'.webp')), 'WEBP', 94):
            raise OSError(f'Could not write {key}')
    return len(conquest_pool())


if __name__ == '__main__':
    print(f'{main()} registered map images exported')

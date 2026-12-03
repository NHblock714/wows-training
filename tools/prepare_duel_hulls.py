"""Rebuild lossless card renders from a local game's indexed model previews."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PySide6.QtGui import QImage

from extract_resources import PinnedResources, file_sha256, load_idx_type, read_pkg_range, safe_child
from extract_ship_catalog import fields, load_gameparams

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))


def prepare(game, build, output, hulls=None):
    if hulls is None:
        from wows_training.duel_fleet_catalog import HULLS
        hulls = HULLS
    index_file = game/'bin'/build/'idx/gui.idx'
    index = load_idx_type()[0](index_file)
    sources = {}
    output.mkdir(parents=True, exist_ok=True)
    entries = dict(index.list_paths())
    for key, ship in hulls.items():
        for directory, kind in (('ship_previews/medium','render'), ('ship_previews','render'),
                                ('ship_previews_ds','render'), ('ships_silhouettes','silhouette'),
                                ('ship_icons','silhouette')):
            path = f"gui/{directory}/{ship['ship_index']}.png"
            info = entries.get(path)
            if info is None:
                continue
            package = safe_child(game/'res_packages', index.volume_name(info.volume_id))
            data, proof = read_pkg_range(package, info)
            rgba = QImage.fromData(data, 'PNG').convertToFormat(QImage.Format.Format_RGBA8888)
            if rgba.isNull():
                raise ValueError(f'Invalid client PNG: {path}')
            pixels = np.frombuffer(rgba.constBits(), dtype=np.uint8).reshape(rgba.height(), rgba.width(), 4)
            ys, xs = np.nonzero(pixels[:, :, 3])
            if len(xs) >= 32:
                break
        else:
            raise ValueError(f"No same-ID client preview or silhouette: {ship['ship_index']}")
        x, y, right, bottom = int(xs.min()), int(ys.min()), int(xs.max())+1, int(ys.max())+1
        cropped = rgba.copy(x, y, right-x, bottom-y)
        target = output/(key+'.webp')
        if not cropped.save(str(target), 'WEBP', 100):
            raise OSError(f'Cannot encode {target}')
        fmt = QImage.Format.Format_ARGB32_Premultiplied
        if QImage(str(target)).convertToFormat(fmt) != cropped.convertToFormat(fmt):
            raise ValueError(f'Hull pixels changed for {key}')
        sources[key] = dict(ship_id=ship['ship_id'], name=ship['name'], path=path, art_status=kind,
                            ship_index=ship['ship_index'], size=[rgba.width(), rgba.height()],
                            rgba_crop=[x,y,right,bottom], crc32=proof['crc32'],
                            sha256=hashlib.sha256(data).hexdigest(), webp_sha256=file_sha256(target))
    provenance = dict(build=build, index='gui.idx', index_sha256=file_sha256(index_file),
                      source='WoWS client model preview, CRC32 verified', hulls=sources)
    (output/'sources.json').write_text(json.dumps(provenance, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    return len(sources)


def prepare_equipment(game, build, output, wanted=None):
    """Record the ASIA base loadout slots, including mutually exclusive choices."""
    vfs = PinnedResources(game, build)
    raw, proof = vfs.read('content/GameParams.data')
    del vfs
    regions, diagnostics = load_gameparams(raw)
    params = regions['ASIA']
    if wanted is None:
        from wows_training.duel_fleet_catalog import HULLS
        wanted = {hull['ship_id'] for hull in HULLS.values()}
    ships = {}
    for source in params.values():
        ship = fields(source)
        sid = str(ship.get('id'))
        if sid not in wanted or fields(ship.get('typeinfo')).get('type') != 'Ship':
            continue
        slots = []
        for slot_source in fields(ship.get('ShipAbilities')).values():
            native_slot = fields(slot_source)
            choices = []
            for ident, variant in native_slot.get('abils', ()):
                definition = fields(fields(params.get(ident)).get(variant))
                choices.append(dict(id=ident, variant=variant, type=definition.get('consumableType'),
                                    title=definition.get('titleIDs'), seconds=definition.get('workTime'),
                                    charges=definition.get('numConsumables')))
            if choices:
                slots.append(dict(slot=native_slot['slot'], choices=choices))
        ships[sid] = sorted(slots, key=lambda s: s['slot'])
    if set(ships) != wanted:
        raise ValueError('Missing native equipment data for one or more curated ship IDs')
    result = dict(build=build, region='ASIA', gameparams_sha256=diagnostics['source_sha256'],
                  index_sha256=proof['idx_sha256'], ships=ships)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--build', required=True)
    parser.add_argument('--output', type=Path, default=ROOT/'src/wows_training/desktop/duel_web/hulls')
    parser.add_argument('--equipment', action='store_true', help='Also extract native GameParams consumable slots')
    args = parser.parse_args()
    if not args.build.isdigit():
        parser.error('Expected a numeric client build ID.')
    print(f'{prepare(args.game.resolve(), args.build, args.output)} native hull renders verified')
    if args.equipment:
        prepare_equipment(args.game.resolve(), args.build, args.output.parent/'native_equipment.json')

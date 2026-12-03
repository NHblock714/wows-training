"""Export small browser-ready sprites from two indexes in an installed WoWS build."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path

from PIL import Image

from extract_resources import file_sha256, load_idx_type, read_pkg_range, safe_child


PARTICLES = {
    'deck-fire': ('ScreenFire_8x8', 8, [4, 10, 16, 22, 28, 34, 41, 48]),
    'smoke': ('Smoke_1_white_8x8', 8, [2, 8, 13, 19, 25, 32, 40, 48]),
    'wake': ('top_wave_foam_color_6x6', 6, [3, 7, 11, 15, 19, 23, 27, 31]),
    'splash': ('Water_splashes_7x7', 7, [1, 5, 9, 14, 19, 25, 32, 39]),
    'repair': ('Cross2', 1, [0]),
}
HUD = {
    'radar': 'gui/consumables/consumable_PCY020_RLSSearchPremium.png',
    'hydro': 'gui/consumables/consumable_PCY016_SonarSearchPremium.png',
    'torpedo': 'gui/ammo/torpedo.png',
    'sonar-pulse': 'gui/battle_hud/markers/hydrophone_zone/icon_hydrophone_round.png',
}


def strip(image, grid, frames):
    size = 64
    result = Image.new('RGBA', (len(frames)*size, size))
    for i, frame in enumerate(frames):
        x, y = frame % grid, frame // grid
        rect = (round(image.width*x/grid), round(image.height*y/grid),
                round(image.width*(x+1)/grid), round(image.height*(y+1)/grid))
        result.paste(image.crop(rect).resize((size, size), Image.Resampling.LANCZOS), (i*size, 0))
    return result


def export(game, build, output):
    idx_root = game / 'bin' / build / 'idx'
    output.mkdir(parents=True, exist_ok=True)
    index_type, _ = load_idx_type()
    manifest = {'build': build, 'indices': {}, 'assets': {}}
    for filename, sources in [('gui.idx', HUD),
                              ('particles.idx', {k: f'particles/animated/{v[0]}.dds' for k, v in PARTICLES.items()})]:
        index = index_type(idx_root/filename)
        manifest['indices'][filename] = file_sha256(idx_root/filename)
        entries = dict(index.list_paths())
        for key, path in sources.items():
            row = entries[path]
            volume = index.volume_name(row.volume_id)
            raw, proof = read_pkg_range(safe_child(game/'res_packages', volume), row)
            image = Image.open(BytesIO(raw)).convert('RGBA')
            source = dict(index=filename, package=volume, path=path, crc32=proof['crc32'],
                          sha256=hashlib.sha256(raw).hexdigest(), source_size=image.size)
            if key in PARTICLES:
                _, grid, frames = PARTICLES[key]
                image = strip(image, grid, frames)
                source.update(input_grid=grid, frame_indices=frames)
            if key == 'repair':
                source['tint_rgb'] = [148, 255, 192]
                tinted = Image.new('RGBA', image.size, tuple(source['tint_rgb']))
                tinted.putalpha(image.getchannel('A'))
                image = tinted
            asset = output/(key+'.webp')
            image.save(asset, lossless=True)
            manifest['assets'][asset.name] = dict(source, output_size=image.size, output_sha256=file_sha256(asset))
    (output/'sources.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game', type=Path)
    parser.add_argument('build', type=int)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    export(args.game, str(args.build), args.output)

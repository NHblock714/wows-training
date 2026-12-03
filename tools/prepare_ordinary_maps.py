import argparse
"""Extract client minimap textures and cross-check full-art bounds against the pinned reference."""
from pathlib import Path
import hashlib
import json
import re
import struct

from extract_resources import PinnedResources
from extract_background_schema import original_bounds_from_settings,png_dimensions

ROOT=Path(__file__).resolve().parents[1]
FILES={'map_settings':'space.settings','map_water':'minimap_water.png','map_minimap':'minimap.png'}


def translations(path, prefix='IDS_SPACES/'):
    raw=path.read_bytes();magic,rev,n,keys,values=struct.unpack_from('<5I',raw)
    if magic!=0x950412DE or n>200000:raise ValueError('Unexpected language table')
    result={}
    for i in range(n):
        length,pos=struct.unpack_from('<II',raw,keys+i*8);key=raw[pos:pos+length].decode('utf8','replace')
        if key.startswith(prefix):
            length,pos=struct.unpack_from('<II',raw,values+i*8);result[key]=raw[pos:pos+length].decode('utf8','replace').split('\0')[0]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', type=Path, required=True)
    game = parser.parse_args().game
    root=ROOT/'ordinary_profiles';old=PinnedResources(game,'13357625')
    known=set(json.loads((ROOT/'runtime_bundle/bundle.json').read_text(encoding='utf8'))['maps'])
    reference=json.loads((ROOT/'artifacts/ordinary-20261113/model-reference/minimaps.json').read_text(encoding='utf8'))
    for version,vfs in (('15.9.0.13357625',old),('15.10.0.13533378',PinnedResources(game,'13533378'))):
        maps={};labels=translations(vfs.build_root/'res/texts/zh_sg/LC_MESSAGES/global.mo')
        ids=({s.split('/')[1] for s in vfs.entries if re.fullmatch('spaces/[0-9]{2}_[A-Za-z0-9_]+/minimap.png',s)}-known
            if version.startswith('15.9.') else set(reference))
        for name in sorted(ids):
            if any(f'spaces/{name}/{n}' not in vfs.entries for n in FILES.values()):continue
            payloads={k:vfs.read(f'spaces/{name}/{n}')[0] for k,n in FILES.items()}
            bounds,derivation=original_bounds_from_settings(payloads['map_settings']);dims=png_dimensions(payloads['map_minimap']);wdims=png_dimensions(payloads['map_water'])
            current=version.startswith('15.10.')
            if current and bounds!={k:reference[name][field] for k,field in (('min_x','minX'),('max_x','maxX'),('min_z','minZ'),('max_z','maxZ'))}:continue
            rel={};hashes={}
            for k,n in FILES.items():
                raw=payloads[k];hashes[k]=hashlib.sha256(raw).hexdigest();existing=root/'maps'/name/n
                path=existing if not current or (existing.exists() and existing.read_bytes()==raw) else root/'maps1510'/name/n
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw);rel[k]=path.relative_to(root).as_posix()
            maps[name]={'status':'reference_bounds_match' if current else 'statically_verified_standard_mapping',
                'original_bounds_engine':bounds,'minimap_dimensions_pixels':dims,'water_dimensions_pixels':wdims,
                'source_hashes':hashes,'source_paths':rel,'native_identity_mapping_scope':not current,'manual_visual_validation':False,
                'derivation':derivation,'label':labels.get('IDS_SPACES/'+name.upper()) or name}
        target=root/('maps-15.10.json' if version.startswith('15.10.') else 'maps-15.9.json')
        target.write_text(json.dumps({'version':version,'maps':maps},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        print(target.name,len(maps),hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=='__main__':main()

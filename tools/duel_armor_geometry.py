"""Join pinned client armor meshes to names and GameParams thicknesses."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import math
import re
from struct import iter_unpack, unpack_from

import pefile


# The material table offset and its anchors were verified in builds 13533378 and 13699633.
MATERIAL_TABLE_RVA = 0x2A8FAB0
MATERIAL_COUNT = 255
ZONE_MATERIALS = {
    'bow': (('Bow_ConstrSide', 'Bow_Belt', 'SideBow', 'Dual_Bow_Bow_ConstrSide', 'Dual_SSC_Bow_ConstrSide'),),
    'midsection': (('SSC_ConstrSide', 'SideSSC', 'Dual_SSC_SSC_ConstrSide'),
                   ('Cas_Belt', 'SideCas', 'Dual_Cas_Cas_Belt', 'ConstrSide')),
    'superstructure': (('SS_Side', 'SideSS', 'Dual_SS_SS_Side'),),
    'side': (('Belt',), ('Cit_Belt', 'OCit_Belt', 'Cit_Side', 'SideCit', 'Dual_Cit_Cas_Belt', 'Dual_Cas_OCit_Belt'),
             ('Cas_Belt', 'SideCas', 'Dual_Cas_Cas_Belt', 'ConstrSide', 'SSC_ConstrSide')),
    'citadel': (('Cit_Belt', 'OCit_Belt', 'Cit_Side', 'SideCit', 'Dual_Cit_Cit_Side'),
                ('Dual_Cit_Cas_Belt', 'Dual_Cas_OCit_Belt', 'Dual_Cit_Cas_Side', 'Dual_Cit_SSC_Side',
                 'Dual_OCit_OCit_Side', 'Cit_Inclin', 'InclinCit', 'Dual_Cit_Cit_Inclin')),
}


# Some hulls use a combined compartment name for a side or a sloped wall.
# The game material identifies the adjoining volume even when the generic Belt
# is missing. A Cit_Bulge plate is the citadel boundary behind the outer hull;
# its thickness is never added to the belt by this extractor.
EXTRA_MATERIALS = {
    'bow': (('Dual_Cas_Bow_Belt', 'Dual_Cit_Bow_Belt', 'Dual_Cas_Bow_Side'),),
    'midsection': (('Dual_Cas_SSC_Belt', 'Dual_Cas_OCit_Belt', 'Dual_Cit_Cas_Belt'),),
    'superstructure': (),
    'side': (('Dual_Cas_SSC_Belt', 'Dual_OCit_OCit_Side', 'Dual_Cit_Cit_Side'),
             ('Bulge', 'Cit_Bulge', 'Dual_Cit_Cas_Bulge')),
    'citadel': (('Dual_Cit_Cas_Inclin', 'Dual_Cit_SSC_Inclin', 'Dual_Cit_Bow_Inclin', 'Dual_Cit_St_Inclin'),
                ('Cit_Bulge', 'Dual_Cit_Cas_Bulge', 'Dual_Cit_SSC_Bulge')),
}


@dataclass
class ArmorShape:
    area: float = 0.
    broadside: float = 0.
    low_y: float = math.inf
    high_y: float = -math.inf
    low_z: float = math.inf
    high_z: float = -math.inf

    def merge(self, area, broadside, low_y, high_y, low_z, high_z):
        self.area += area
        self.broadside += broadside
        self.low_y, self.high_y = min(self.low_y, low_y), max(self.high_y, high_y)
        self.low_z, self.high_z = min(self.low_z, low_z), max(self.high_z, high_z)


def armor_materials(path):
    raw = path.read_bytes()
    image = pefile.PE(data=raw, fast_load=True)
    pointers = image.get_data(MATERIAL_TABLE_RVA, MATERIAL_COUNT * 8)
    if len(pointers) != MATERIAL_COUNT * 8:
        raise ValueError('Incomplete native armor material table')
    names = tuple(image.get_data(pointer - image.OPTIONAL_HEADER.ImageBase, 64).split(b'\0', 1)[0].decode('ascii')
                  for (pointer,) in iter_unpack('<Q', pointers))
    anchors = {0: 'common', 1: 'zero', 32: 'TurretSide', 48: 'Bow_ConstrSide', 56: 'Cas_Belt',
               61: 'Cit_Belt', 77: 'OCit_Belt', 104: 'Belt', 254: 'Dual_Cit_SS_Deck'}
    if not all(names[index] == name for index, name in anchors.items()) or not all(
            re.fullmatch('[A-Za-z0-9_]+', name) for name in names):
        raise ValueError('Native armor material table has changed')
    return names, hashlib.sha256(raw).hexdigest()


def armor_areas(payload):
    """Return full and broadside-projected areas by native plate key."""
    if len(payload) < 72:
        raise ValueError('Incomplete merged geometry header')
    count = unpack_from('<I', payload, 0x14)[0]
    table = unpack_from('<q', payload, 0x40)[0]
    if count > 1024 or (count and (table < 72 or table + count * 32 > len(payload))):
        raise ValueError('Incomplete armor prototype table')
    areas = defaultdict(ArmorShape)
    for index in range(count):
        prototype = table + index * 32
        size, _, _, pointer = unpack_from('<Qqqq', payload, prototype)
        start = prototype + pointer
        end = start + size
        if start < 72 or end > len(payload) or size < 32 or size % 16:
            raise ValueError('Invalid armor BVH extent')
        node_count = unpack_from('<I', payload, start + 28)[0]
        if not 0 < node_count <= (size - 32) // 32:
            raise ValueError('Invalid armor BVH node count')
        offset = start + 32
        for _ in range(node_count):
            if offset + 32 > end:
                raise ValueError('Truncated armor BVH node')
            key = unpack_from('<I', payload, offset)[0]
            vertices = unpack_from('<I', payload, offset + 28)[0]
            next_offset = offset + 32 + vertices * 16
            if key & 0xFF00FF00 or (key & 255) >= MATERIAL_COUNT or vertices % 3 or next_offset > end:
                raise ValueError('Invalid armor BVH plate')
            points = iter_unpack('<fff4x', memoryview(payload)[offset + 32:next_offset])
            for (x, y, z), (x1, y1, z1), (x2, y2, z2) in zip(points, points, points):
                yz = (y1-y) * (z2-z) - (z1-z) * (y2-y)
                zx = (z1-z) * (x2-x) - (x1-x) * (z2-z)
                xy = (x1-x) * (y2-y) - (y1-y) * (x2-x)
                if not all(math.isfinite(value) for value in (yz, zx, xy)):
                    raise ValueError('Invalid armor triangle positions')
                areas[key].merge(math.hypot(yz, zx, xy) / 2, abs(yz) / 2,
                                 min(y, y1, y2), max(y, y1, y2), min(z, z1, z2), max(z, z1, z2))
            offset = next_offset
        if offset != end:
            raise ValueError('Unread armor BVH entries')
    return areas


def hull_geometry(resources, model):
    if not isinstance(model, str) or not model.endswith('.model'):
        return {}, {}
    base = model.removesuffix('.model')
    areas, sources = defaultdict(ArmorShape), {}
    for part in ('', '_Bow', '_MidFront', '_MidBack', '_Stern'):
        path = base + part + '.geometry'
        if path not in resources.entries:
            continue
        raw, _ = resources.read(path)
        part_areas = armor_areas(raw)
        if not part_areas:
            continue
        for key, shape in part_areas.items():
            areas[key].merge(shape.area, shape.broadside, shape.low_y, shape.high_y, shape.low_z, shape.high_z)
        sources[path] = hashlib.sha256(raw).hexdigest()
        # The intact model normally contains the complete armor BVH.
        if not part:
            break
    return areas, sources


def citadel_covering_belts(materials, areas, positive):
    """A generic Belt can protect the whole core when its ends match both bulkheads."""
    fore = [shape for key, shape in areas.items() if materials[key & 255] in ('Cit_FwdTrans', 'OCit_FwdTrans')]
    aft = [shape for key, shape in areas.items() if materials[key & 255] in ('Cit_AftTrans', 'OCit_AftTrans')]
    if not fore or not aft:
        return []
    low_z, high_z = min(shape.low_z for shape in fore + aft), max(shape.high_z for shape in fore + aft)
    low_y, high_y = min(shape.low_y for shape in fore + aft), max(shape.high_y for shape in fore + aft)
    tolerance = (high_z - low_z) * .05
    if tolerance <= 0 or low_y >= high_y:
        return []
    return [key for key, shape in areas.items() if key in positive and materials[key & 255] == 'Belt'
            and shape.broadside > shape.area / 10
            and abs(shape.low_z - low_z) <= tolerance and abs(shape.high_z - high_z) <= tolerance
            and max(shape.low_y, low_y) < min(shape.high_y, high_y) and shape.low_y <= .05 and shape.high_y >= -.05]


def representative_plates(materials, thicknesses, areas):
    plates = {}
    positive = {key: thicknesses[key] for key, shape in areas.items()
                if key in thicknesses and thicknesses[key] > 0 and shape.area > 0
                and shape.broadside > shape.area / 10}
    exposed = {key for key in positive if areas[key].high_y > .05}
    upper = {key for key in exposed if areas[key].low_y >= -.05}
    clear_of_waterline = {key for key in upper if areas[key].low_y > .05}
    waterline = {key for key in positive if areas[key].low_y <= .05 and areas[key].high_y >= -.05}
    eligible = {'bow': (positive,), 'midsection': (clear_of_waterline, upper, exposed), 'superstructure': (upper,),
                'side': (waterline,), 'citadel': (positive,)}
    for zone, priorities in ZONE_MATERIALS.items():
        matches = ((pool, names) for pool in eligible[zone] for names in priorities)
        for pool, names in matches:
            candidates = [key for key in pool if materials[key & 255] in names]
            if not candidates:
                continue
            if zone == 'side':
                # Keep the upper waterline plate when a model divides the belt in vertical layers.
                selected = max(candidates, key=lambda key: (areas[key].high_y, areas[key].broadside, -key))
            else:
                selected = max(candidates, key=lambda key: (areas[key].broadside, -key))
            plates[zone] = {'plate_id': selected, 'material': materials[selected & 255], 'layer': selected >> 16,
                            'mm': positive[selected], 'basis': 'named_plate',
                            'verified_candidates_mm': sorted(set(positive[key] for key in candidates))}
            break
    if 'citadel' not in plates:
        belts = citadel_covering_belts(materials, areas, positive)
        if belts:
            # Choose the highest qualifying waterline section, e.g. Vermont's 406 mm upper belt.
            key = max(belts, key=lambda key: (areas[key].high_y, areas[key].broadside, -key))
            plates['citadel'] = {'plate_id': key, 'material': 'Belt', 'layer': key >> 16, 'mm': positive[key],
                                 'basis': 'belt_spans_verified_core',
                                 'verified_candidates_mm': sorted(set(positive[key] for key in belts))}
    # Preserve geometric selections above. For missing positions, try the remaining
    # named boundaries first in the model, then in this exact hull's GameParams.
    for zone, priorities in ZONE_MATERIALS.items():
        if zone in plates:
            continue
        groups = priorities + EXTRA_MATERIALS[zone]
        for pool, basis in ((positive, 'named_geometry_section'), (thicknesses, 'gameparams_named_section')):
            for group in groups:
                candidates = [key for key in pool if materials[key & 255] in group]
                if candidates:
                    break
            else:
                continue
            if basis == 'gameparams_named_section':
                # Without a mesh, prefer the explicitly named material and then its
                # first positive authored layer. Record every alternative thickness.
                key = min(candidates, key=lambda n: (group.index(materials[n & 255]), n >> 16, n))
            else:
                key = max(candidates, key=lambda n: (areas[n].broadside, -n))
            plates[zone] = dict(plate_id=key, material=materials[key & 255], layer=key >> 16,
                                mm=thicknesses[key], basis=basis,
                                verified_candidates_mm=sorted({thicknesses[n] for n in candidates}))
            break
    return plates

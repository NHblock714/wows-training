"""Read hardpoint directions from a pinned BWDB assets.bin file.

The model layout follows the MIT-licensed wows-toolkit wowsunpack descriptions
in models/assets_bin.rs and models/visual.rs. Only the path table, string IDs
and node transforms are used here.
"""
from collections import defaultdict
from functools import lru_cache
from math import atan2, degrees, isfinite
from struct import unpack_from


def matrix_product(left, right):
    return tuple(sum(left[k*4+row] * right[col*4+k] for k in range(4))
                 for col in range(4) for row in range(4))


class HardpointFacings:
    """Resolve launch mounts in the ship's coordinate system."""

    def __init__(self, data):
        self.data = data
        if self.read('<II', 0) != (0x42574442, 0x01010000):
            raise ValueError('Unsupported client model database layout')
        self.strings = self.hashmap(0x10, 8)
        self.string_base = 0x10 + self.read('<q', 0x30)[0]
        self.resources = self.hashmap(0x38, 16)
        count, _, rel = self.read('<IIq', 0x50)
        offset = 0x50 + rel
        self.paths = {}
        visual_leaves = []
        for addr in range(offset, offset + count*32, 32):
            node, parent, size, _, ptr = self.read('<QQIIq', addr)
            name = self.blob(addr+16+ptr, size).rstrip(b'\0').decode('utf-8', errors='replace')
            self.paths[node] = parent, name
            if name.endswith('.visual'):
                visual_leaves.append(node)
        self.visual = defaultdict(list)
        for node in visual_leaves:
            path = self.path(node)
            directory, _, _ = path.rpartition('/')
            self.visual[directory.casefold()].append((path, node))
        self.databases = []
        count, _, rel = self.read('<IIq', 0x60)
        offset = 0x10 + rel
        for addr in range(offset, offset + count*24, 24):
            _, _, size, _, ptr = self.read('<IIIIq', addr)
            self.databases.append((addr+ptr, size))

    def read(self, spec, offset):
        if offset < 0:
            raise ValueError('Model database offset underflow')
        return unpack_from(spec, self.data, offset)

    def blob(self, offset, size):
        if offset < 0 or offset+size > len(self.data):
            raise ValueError('Model database slice outside resource')
        return self.data[offset:offset+size]

    def hashmap(self, at, stride):
        count, _, buckets, values = self.read('<IIqq', at)
        return count, at+buckets, at+values, stride

    def lookup(self, table, identifier):
        count, buckets, values, stride = table
        if not count:
            return None
        for probe in range(count):
            slot = (identifier + probe) % count
            key, occupied = self.read('<II' if stride == 8 else '<QQ', buckets + slot*stride)
            if key == 0 and occupied == 0:
                return None
            if key == identifier:
                return self.read('<I', values + slot*4)[0]
        return None

    @lru_cache(maxsize=4096)
    def name(self, identifier):
        relative = self.lookup(self.strings, identifier)
        if relative is None:
            return ''
        start = self.string_base + relative
        end = self.data.find(b'\0', start, start+512)
        return self.data[start:end].decode('utf-8', errors='replace') if end >= 0 else ''

    def path(self, node):
        parts = []
        for _ in range(100):
            if node not in self.paths:
                break
            node, leaf = self.paths[node]
            if leaf:
                parts.append(leaf)
        return '/'.join(reversed(parts))

    def record(self, node, blob, size):
        location = self.lookup(self.resources, node)
        if location is None or location & 255 != blob*4:
            return None
        start, length = self.databases[blob]
        offset = 16 + (location >> 8)*size
        return start+offset if offset+size <= length else None

    def directions_in(self, node):
        # A VisualPrototype's fixed header holds the name map and parent and
        # matrix arrays. Matrices are column-major and sections are the same hull.
        start = self.record(node, 1, 0x70)
        if start is None:
            return {}
        count = self.read('<I', start)[0]
        if not count or count > 65_535:
            return {}
        names, indexes, _, matrices, parents = (start + value for value in self.read('<5q', start+8))
        result = {}
        for offset in range(count):
            name = self.name(self.read('<I', names + offset*4)[0])
            if not name.startswith('HP_'):
                continue
            current = self.read('<H', indexes + offset*2)[0]
            world = self.read('<16f', matrices + current*64)
            for _ in range(count):
                current = self.read('<H', parents + current*2)[0]
                if current >= count:
                    break
                world = matrix_product(self.read('<16f', matrices + current*64), world)
            if isfinite(world[8]) and isfinite(world[10]) and abs(world[8])+abs(world[10]) > .01:
                result[name] = round(degrees(atan2(world[8], world[10])), 4)
        return result

    @lru_cache(maxsize=300)
    def for_model(self, model):
        directory, _, leaf = model.casefold().rpartition('/')
        visuals = self.visual.get(directory, ())
        if not visuals and directory.startswith('content/'):
            visuals = self.visual.get(directory[8:], ())
        # Some paints have another model in the same location. The base model
        # and its segmented visuals take precedence over cosmetic variants.
        stem = leaf.removesuffix('.model')
        result = {}
        for path, node in sorted(visuals, key=lambda item: (not item[0].rsplit('/', 1)[-1].casefold().startswith(stem), item[0])):
            for name, direction in self.directions_in(node).items():
                result.setdefault(name, direction)
        return result

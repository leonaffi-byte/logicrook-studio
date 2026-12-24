# SPDX-License-Identifier: MPL-2.0
"""XC3000 and XC3000A grid with split long lines and periodic CLB variants."""
from collections import defaultdict
from open_xc4k_2000 import Classic
from open_xc4k_fabric import blank, mask_value, set_field


def tile_name(x, y, w, h, small):
    side = 'W' if x == 0 else 'E' if x == w-1 else ''
    end = 'S' if y == 0 else 'N' if y == h-1 else ''
    idx = (y + 2*(w-1-x)) % 3
    if side == 'E' and idx == 1 and y == h-2:
        idx = 3
    suffix = ('_S' if small else '_L') if end == 'N' or (end and side) else ''
    return 'CLB'+('_' if side or end else '')+end+side+str(idx)+suffix


def idle(tile):
    word = blank(tile)
    choices = dict(MUX_F2='B', MUX_G2='B', MUX_F3='C', MUX_G3='C', MUX_F4='D', MUX_G4='D',
                   MUX_DX='F', MUX_DY='F', MUX_X='F', MUX_Y='QY', IFF_MODE='FF', MUX_O='O',
                   T=0, DONETIME='BEFORE', RESETTIME='AFTER', READBACK_MODE='DISABLE',
                   REPROGRAM_ENABLE=127)
    for name, field in tile['fields'].items():
        attribute = name.split('.')[-1]
        if attribute in choices:
            word = set_field(word, field, choices[attribute])
        elif attribute == 'MODE':
            word = set_field(word, field, 'FG' if name == 'CLB.MODE' else 'DISABLE')
    for name, field in tile['mux'].items():
        if '_T[' in name and 'TIE_1' in field[1]:
            word = set_field(word, field, 'TIE_1')
    return word


class Series3(Classic):
    series3 = True

    def __init__(self, db, part):
        self.info = db['parts'][part]
        db = db[self.info['family']]
        self.w, self.h = w, h = self.info['size']
        self.small = self.info['small']
        self.tiles, self.origin, self.base, self.extra = {}, {}, {}, []
        self.graph = defaultdict(list)
        self.regions = db['regions']
        self.links = {}
        for name, mapping in db['links'].items():
            dx, dy = dict(W=(-1, 0), E=(1, 0), S=(0, -1), N=(0, 1))[name[-1]]
            for src, target in mapping.items():
                self.links[src] = dx, dy, target
        self.frames = 0
        templates = {}
        defaults = {}
        self.split_zero = set()
        for x in reversed(range(w)):
            self.height = 0
            for y in range(h):
                if y == h//2 and not self.small:
                    kind = 'LLV'+('_W' if not x else '_E' if x == w-1 else '')
                    for _, _, p, _ in db['tiles'][kind]['switches']:
                        self.split_zero.add((self.frames+p-1, self.height))
                    self.height += 1
                kind = tile_name(x, y, w, h, self.small)
                tile = db['tiles'][kind]
                key = x, y
                self.tiles[key] = kind, tile
                self.origin[key] = self.frames, self.height
                if kind not in defaults:
                    defaults[kind] = idle(tile)
                    templates[kind] = list(self.arcs(tile))
                self.base[key] = defaults[kind]
                self.height += tile['h']
                for i, (a, b) in enumerate(tile['extra']):
                    north = db['tiles'][tile_name(x, y+1, w, h, self.small)]
                    self.extra.append((key, (x, y+1), a*north['h']+b, tile['w']*tile['h']+i))
                nodes = {}
                for src, dst, mask, value in templates[kind]:
                    if src not in nodes:
                        nodes[src] = self.wire(key, src)
                    if dst not in nodes:
                        nodes[dst] = self.wire(key, dst)
                    self.graph[nodes[src]].append((nodes[dst], key, mask, value))
            self.frames += tile['w']
        # Disable horizontal edge bridges and, on the small die, vertical ones.
        for kind, key in [('LLH_S', (w//2, 0)), ('LLH_N', (w//2, h-1)),
                          ('LLVS_W', (0, h//2)), ('LLVS_E', (w-1, h//2))]:
            if kind.startswith('LLVS') and not self.small:
                continue
            for _, _, pos, _ in db['tiles'][kind]['switches']:
                self.base[key] &= ~(1 << (pos-1))

    @staticmethod
    def arcs(tile):
        for src, dst, p, both in tile['switches']:
            if dst.startswith(('IOCLK_', 'ACLK', 'IMUX_TBUF_')):
                continue
            mask, value = mask_value([p], 1) if p else (0, 0)
            yield src, dst, mask, value
            if both:
                yield dst, src, mask, value
        for dst, (pos, choices) in tile['mux'].items():
            if dst.startswith(('IMUX_TBUF', 'IMUX_IOCLK')):
                continue
            for src, v in choices.items():
                if src.startswith(('TIE_', 'off', '~', 'SPECIAL_', 'ACLK', 'IOCLK_')):
                    continue
                if dst == 'IMUX_CLB_K' and src != 'GCLK_V':
                    continue
                yield src, dst, *mask_value(pos, v)

    def wire(self, key, name):
        x, y = key
        if '.' in name:
            side, name = name.split('.')
            dx, dy = dict(E=(1, 0), N=(0, 1), S=(0, -1))[side]
            x, y = x+dx, y+dy
        region = self.regions.get(name)
        if region == 'GLOBAL':
            return 0, 0, name
        if region in ('LONG_H', 'LONG_H_IO0'):
            return (self.w-1 if region == 'LONG_H_IO0' and x >= self.w//2 else 0), y, name
        if region:
            split = region == 'LONG_V_IO0' or (region == 'LONG_V' and not self.small)
            return x, (self.h-1 if split and y >= self.h//2 else 0), name
        while name in self.links:
            dx, dy, target = self.links[name]
            if not (0 <= x+dx < self.w and 0 <= y+dy < self.h):
                break
            x, y, name = x+dx, y+dy, target
        return x, y, name

    def payload(self, words):
        from open_xc4k_fabric import Fabric
        scattered = words.copy()
        for key, neighbor, bit, source in self.extra:
            scattered[neighbor] = ((scattered[neighbor] & ~(1 << bit)) |
                                   (((words[key] >> source) & 1) << bit))
        frames = Fabric.payload(self, scattered)
        for frame, bit in self.split_zero:
            frames[frame] &= ~(1 << bit)
        return frames

    def gather(self, words):
        for key, neighbor, bit, target in self.extra:
            words[key] |= ((words[neighbor] >> bit) & 1) << target
            words[neighbor] = (words[neighbor] & ~(1 << bit)) | (self.base[neighbor] & (1 << bit))
        return words

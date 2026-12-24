# SPDX-License-Identifier: MPL-2.0
"""XC2064 and XC2018 physical layout. See Project Combine xc2000/expand.rs."""
from collections import defaultdict
import re
from open_xc4k_fabric import Fabric, blank, mask_value, set_field


def tile_name(x, y, w, h):
    side = 'W' if x == 0 else 'E' if x == w-1 else ''
    end = 'S' if y == 0 else 'N' if y == h-1 else ''
    if end:
        return 'CLB_'+end+('E1' if x == w-2 else side)
    if side:
        return 'CLB_'+('M' if y == h//2-1 else '')+side
    return 'CLB'


def serial(height, frames, series3=False):
    """XACT raw stream, with postamble and final alignment ones."""
    length = 40 + (height+4)*len(frames) + 4
    # Project Combine's XC3000 parser counts through the byte boundary
    # and consumes a final FF. XACT 5.1 XC2064 counts the four postamble bits.
    aligned = (length+7)//8*8
    count = (aligned if series3 else length)+1
    data = '111111110010'+format(count, '024b')+'1111'
    data += ''.join('0'+format(f, f'0{height}b')[::-1]+'111' for f in frames)
    data += '1111' + '1'*(-length % 8)
    if count > aligned:
        data += '1'*8
    return int(data, 2).to_bytes(len(data)//8, 'big')


def parse_serial(fabric, data):
    bits = ''.join(f'{b:08b}' for b in data)
    length = 44 + (fabric.height+4)*fabric.frames
    aligned = (length+7)//8*8
    count = (aligned if fabric.series3 else length)+1
    if (len(bits) != aligned+8*(count > aligned) or bits[:12] != '111111110010' or
            int(bits[12:36], 2) != count or bits[36:40] != '1111' or '0' in bits[length-4:]):
        raise ValueError('bad XC2000 header, count or postamble')
    result = []
    for start in range(40, length-4, fabric.height+4):
        frame = bits[start:start+fabric.height+4]
        if frame[0] != '0' or frame[-3:] != '111':
            raise ValueError('bad XC2000 frame')
        result.append(int(frame[1:-3][::-1], 2))
    return result


def idle(tile):
    word = blank(tile)
    for name, value in [('MODE', 'FG'), ('MUX_F1', 'A'), ('MUX_F2', 'B'), ('MUX_F3', 'C'),
                        ('MUX_G1', 'A'), ('MUX_G2', 'B'), ('MUX_G3', 'C'),
                        ('MUX_SET', 'TIE_0'), ('MUX_RES', 'TIE_0'), ('MUX_X', 'F'), ('MUX_Y', 'Q')]:
        word = set_field(word, tile['fields']['CLB.'+name], value)
    for name, field in tile['fields'].items():
        if name.endswith('READBACK_MODE'):
            word = set_field(word, field, 'DISABLE')
    for name, field in tile['mux'].items():
        if name.startswith('IMUX_IO_') and '_T[' in name:
            word = set_field(word, field, 'TIE_1')
    return word


class Classic(Fabric):
    classic = True

    def __init__(self, db, part):
        self.info = db['parts'][part]
        db = db['xc2000']
        self.w, self.h = w, h = self.info['size']
        cx, cy = self.info['splits']
        self.tiles, self.origin, self.base, self.extra = {}, {}, {}, {}
        self.graph = defaultdict(list)
        self.regions = db['regions']
        self.links = {}
        self.reflect = {}
        for name, mapping in db['links'].items():
            dx, dy = dict(W=(-1, 0), E=(1, 0), S=(0, -1), N=(0, 1))[name[-1]]
            for src, target in mapping.items():
                self.links[src] = dx, dy, target
        defaults = {k: idle(t) for k, t in db['tiles'].items() if k.startswith('CLB')}
        self.frames = 0
        for x in reversed(range(w)):
            self.height = 0
            for y in range(h):
                self.height += y in cy
                kind = tile_name(x, y, w, h)
                tile = db['tiles'][kind]
                self.tiles[x, y] = kind, tile
                self.origin[x, y] = self.frames, self.height
                self.base[x, y] = defaults[kind]
                self.height += tile['h']
            self.frames += tile['w'] + 2*(x in cx)
        # MAIN_E contributes one bit to the preceding pad mux. Keep one
        # logical owner and scatter/gather it when writing or reading frames.
        for (x, y), (_, t) in self.tiles.items():
            if t['extra']:
                (a, b), = t['extra']
                self.extra[x, y] = (x+1, y), a*t['h']+b, t['w']*t['h']
        # Avoid direction-controlled repeaters. Long lines cross the two
        # repeater columns/rows without consuming these resources.
        blocked = set()
        for x in cx:
            for y in range(h):
                kind = 'BIDIH' + ('_S' if not y else '_N' if y == h-1 else '')
                for name, *_ in db['tiles'][kind]['bidi']:
                    blocked.add(self.wire((x, y), name))
        for y in cy:
            for x in range(w):
                kind = 'BIDIV' + ('_W' if not x else '_E' if x == w-1 else '')
                for name, *_ in db['tiles'][kind]['bidi']:
                    blocked.add(self.wire((x, y-1), name))
        for key, (_, tile) in self.tiles.items():
            for src, dst, p, both in tile['switches']:
                a, b = self.wire(key, src), self.wire(key, dst)
                if a in blocked or b in blocked:
                    continue
                mask, value = mask_value([p], 1) if p else (0, 0)
                self.graph[a].append((b, key, mask, value))
                if both:
                    self.graph[b].append((a, key, mask, value))
            for dst, (pos, choices) in tile['mux'].items():
                for src, v in choices.items():
                    if src.startswith(('TIE_', 'off', '~', 'SPECIAL_', 'ACLK', 'IOCLK_')):
                        continue
                    if dst == 'IMUX_CLB_K' and src != 'GCLK':
                        continue
                    a, b = self.wire(key, src), self.wire(key, dst)
                    if a not in blocked:
                        self.graph[a].append((b, key, *mask_value(pos, v)))

    def pad(self, pin):
        side, i, slot = re.fullmatch(r'IOB_([NEWS])(\d+)_(\d)', self.info['pins'][pin]).groups()
        i = int(i)
        return dict(W=(0, i), E=(self.w-1, i), S=(i, 0), N=(i, self.h-1))[side], f'IO_{side}[{slot}]'

    def wire(self, key, name):
        x, y = key
        if name.startswith('S.'):
            y -= 1
            name = name[2:]
        if name.startswith('E.'):
            x += 1
            name = name[2:]
        region = self.regions.get(name)
        if region == 'GLOBAL':
            return 0, 0, name
        if region == 'LONG_H':
            return 0, y, name
        if region == 'LONG_V':
            return x, 0, name
        return super().wire((x, y), name)

    def payload(self, words):
        scattered = words.copy()
        for key, (neighbor, bit, source) in self.extra.items():
            scattered[neighbor] = ((scattered[neighbor] & ~(1 << bit)) |
                                   (((words[key] >> source) & 1) << bit))
        return super().payload(scattered)

    def gather(self, words):
        for key, (neighbor, bit, target) in self.extra.items():
            words[key] |= ((words[neighbor] >> bit) & 1) << target
            words[neighbor] = (words[neighbor] & ~(1 << bit)) | (self.base[neighbor] & (1 << bit))
        return words

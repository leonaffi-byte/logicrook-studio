# SPDX-License-Identifier: MPL-2.0
"""XC5200 tile expansion, configuration fields and serial framing."""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import re


def database(part=None):
    """Read one architecture or the complete catalogue for a sweep."""
    db = {'parts': {}}
    with gzip.open(Path(__file__).resolve().parents[1] / 'lib' / 'open_xc4k.json.gz') as f:
        if f.readline() != b'{\n':
            raise ValueError('invalid XC4K database')
        models = json.loads(b'{'+f.readline().rstrip(b',\n')+b'}')['models']
        selected = models.get(part.split('-')[0]) if part else None
        if part and not selected:
            return db
        for line in f:
            if line == b'}\n':
                break
            key, _, payload = line.partition(b':')
            family = json.loads(key)
            if selected and family != selected:
                continue
            data = json.loads(payload.rstrip(b',\n'))
            for kind, tile in data['tiles'].items():
                if isinstance(tile, list):
                    base, changes = tile
                    data['tiles'][kind] = dict(data['tiles'][base], **changes)
            for info in data['parts'].values():
                if isinstance(info['pins'], list):
                    labels, offsets = info['pins']
                    pins = {}
                    value = 0
                    for label, delta in zip(labels, offsets, strict=True):
                        value += delta
                        side, index = divmod(value//4, 128)
                        pins[label] = f'IOB_{"WENS"[side]}{index}_{value%4}'
                    info['pins'] = pins
            db['parts'].update(data.pop('parts'))
            if family == 'xc5200':
                db.update(data)
            else:
                db[family] = data
            if selected:
                break
    return db


def mask_value(positions, value):
    mask = bits = 0
    for i, p in enumerate(reversed(positions)):
        bit = 1 << (abs(p)-1)
        mask |= bit
        if bool(value & (1 << i)) != (p < 0):
            bits |= bit
    return mask, bits


def set_field(word, field, value):
    positions, choices = field
    if isinstance(value, str):
        value = choices[value]
    mask, bits = mask_value(positions, value)
    return (word & ~mask) | bits


def idle_mux(name, field):
    pos, choices = field
    if name.startswith('IMUX_IO_O_SN'):
        return choices[name.replace('_SN', '')]
    return (1 << len(pos)) - 1


# Keep inactive switches open and unused outputs high-impedance. Configure
# startup on CCLK with DONE at Q0, GTS at Q1 and GSR at Q2.
DEFAULTS = dict(FF_MODE='FF', MUX_D='F', MUX_DO='DI', SLEW='SLOW', PULL='PULLUP',
                T=1, SCAN_TEST='DISABLE', OUT='SCANPASS', CONFIG_RATE='SLOW',
                CRC=1, DONE_TIMING='Q0', GTS_TIMING='Q1Q4', GSR_TIMING='Q2',
                MUX_CLK='CCLK', OSC1_DIV='D2', OSC2_DIV='D10', DONE_PULLUP=1,
                PROG_PULLUP=1, IO_INPUT_MODE='TTL')


def blank(tile):
    word = (1 << (tile['w'] * tile['h'])) - 1
    for name, field in tile['fields'].items():
        word = set_field(word, field, DEFAULTS.get(name.split('.')[-1], 0))
    for name, field in tile['mux'].items():
        word = set_field(word, field, idle_mux(name, field))
    for _, _, p, *_ in tile['switches']:
        if p:
            word = set_field(word, ([p], {}), 0)
    return word


def offsets(sizes):
    base = 0
    for size in sizes:
        yield base
        base += size


class Fabric:
    classic = False
    series3 = False
    series4 = False

    def __init__(self, db, part):
        self.info = db['parts'][part]
        self.w, self.h = w, h = self.info['size']
        self.tiles = {}
        self.origin = {}
        self.base = {}
        self.graph = defaultdict(list)
        self.regions = db['regions']
        self.links = {}
        self.reflect = {}
        for name, mapping in db['links'].items():
            if name.startswith('PASS_'):
                dx, dy = dict(W=(-1, 0), E=(1, 0), S=(0, -1), N=(0, 1))[name[-1]]
                for src, target in mapping.items():
                    self.links[src] = dx, dy, target
            else:
                self.reflect[name] = mapping
        sizes_x = [8] + [12]*(w-2) + [7]
        sizes_y = [28] + [34]*(h-2) + [28]
        self.frames, self.height = sum(sizes_x)+1, sum(sizes_y)+4
        defaults = {k: blank(t) for k, t in db['tiles'].items()}
        for x, fx in enumerate(reversed(list(offsets(sizes_x)))):
            for y, by in enumerate(offsets(sizes_y)):
                side = 'W' if x == 0 else 'E' if x == w-1 else ''
                end = 'S' if y == 0 else 'N' if y == h-1 else ''
                kind = ('CNR_'+end+side if end and side else
                        'IO_'+(side or end) if side or end else 'CLB')
                key = x, y
                tile = db['tiles'][kind]
                self.tiles[key] = kind, tile
                self.origin[key] = fx + (x < w//2), by + 4*(y >= h//2)
                self.base[key] = defaults[kind]
        # Unused splitters are open. Two edge controls live in the IO rectangle.
        for x in (0, w-1):
            key = x, h//2
            for sw in db['tiles']['LLV_'+('W' if x == 0 else 'E')]['switches']:
                if len(sw) == 5:
                    self.base[key] &= ~(1 << (34*sw[4]))
        templates = {}
        for key, (kind, tile) in self.tiles.items():
            if kind not in templates:
                templates[kind] = list(self.arcs(tile))
            nodes = {}
            for src, dst, mask, bits in templates[kind]:
                if src not in nodes:
                    nodes[src] = self.wire(key, src)
                if dst not in nodes:
                    nodes[dst] = self.wire(key, dst)
                self.graph[nodes[src]].append((nodes[dst], key, mask, bits))

    def wire(self, key, name):
        x, y = key
        region = self.regions.get(name)
        if region:
            if region.endswith('H'):
                x = int(region == 'LONG_H' and x >= self.w//2) * (self.w-1)
            else:
                y = int(region == 'LONG_V' and y >= self.h//2) * (self.h-1)
        elif name in self.links:
            dx, dy, target = self.links[name]
            if 0 <= x+dx < self.w and 0 <= y+dy < self.h:
                x, y, name = x+dx, y+dy, target
            reflected = self.reflect.get(self.tiles[x, y][0], {}).get(name)
            if reflected:
                dx, dy, name = self.links[reflected]
                x, y = x+dx, y+dy
        return x, y, name

    def pad(self, pin):
        side, index, slot = re.fullmatch(r'IOB_([NEWS])(\d+)_(\d)', self.info['pins'][pin]).groups()
        i = int(index)
        return dict(W=(0, i), E=(self.w-1, i), S=(i, 0), N=(i, self.h-1))[side], f'IO[{slot}]'

    @staticmethod
    def arcs(tile):
        for src, dst, p, both in tile['switches']:
            if src.startswith(('LONG_', 'OUT_TBUF', 'OUT_RDBK', 'OUT_BSCAN', 'OUT_STARTUP')):
                continue
            mask, bits = mask_value([p], 1) if p else (0, 0)
            yield src, dst, mask, bits
            if both:
                yield dst, src, mask, bits
        for dst, (pos, choices) in tile['mux'].items():
            for src, value in choices.items():
                if src.startswith(('~', 'LONG_', 'OUT_CLKIOB', 'OUT_PROGTIE', 'TIE_', 'off')):
                    continue
                if dst == 'IMUX_GIN' and not src.startswith('GCLK_'):
                    continue
                if dst == 'IMUX_CLB_CLK' and not src.startswith('GCLK_'):
                    continue
                yield src, dst, *mask_value(pos, value)

    def payload(self, words):
        frames = [(1 << self.height)-1] * self.frames
        for key, word in words.items():
            fx, by = self.origin[key]
            tile = self.tiles[key][1]
            h = tile['h']
            mask = ((1 << h)-1) << by
            for i in range(tile['w']):
                frames[fx+i] = (frames[fx+i] & ~mask) | ((word << by) & mask)
                word >>= h
        return frames


def crc_feed(crc, data):
    for b in data:
        crc ^= (255-b) << 8
        for _ in range(8):
            crc = ((crc << 1) & 65535) ^ (0x8005 if crc & 32768 else 0)
    return crc


def frame_image(height, frames):
    size = (height+7)//8
    count = (38 + len(frames)*(size+5))*8 - 7
    image = bytearray(b'\xff\xf2' + count.to_bytes(3, 'big') + b'\xff')
    crc = 0
    for i, frame in enumerate(frames):
        # Project Combine frame index zero is the first transmitted bit.
        bits = f'{frame:0{height}b}'[::-1].ljust(size*8, '0')
        if i == len(frames)-1:
            if not bits[height-12:height] == '1'*12:
                raise ValueError('configuration overlaps terminal CRC')
            prefix = bits[:height-12].ljust(size*8-12, '0')
            # Append the inverted CRC remainder across the last 12 data
            # bits and 4 check bits.
            partial = '11111110' + prefix
            # Feed non-byte-aligned prefix directly with the running state.
            rem = crc
            for b in partial:
                high = (rem >> 15) ^ (b == '0')
                rem = ((rem << 1) & 65535) ^ (0x8005 if high else 0)
            bits = prefix + f'{65535-rem:016b}'[:12]
        packet = b'\xfe' + int(bits, 2).to_bytes(size, 'big')
        crc = crc_feed(crc, packet)
        trailer = bytes([((~crc >> 8) & 240) | 15, 255, 255, 255])
        crc = crc_feed(crc, trailer)
        image.extend(packet + trailer)
    if crc:
        raise ValueError('CRC construction failed')
    return bytes(image) + b'\xfe' + b'\xff'*31

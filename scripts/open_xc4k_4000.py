# SPDX-License-Identifier: MPL-2.0
"""XC4000, XC4000X and Spartan geometry and serial CRC."""
from collections import defaultdict
from open_xc4k_3000 import Series3
from open_xc4k_fabric import Fabric, blank, mask_value, set_field


def tile_name(x, y, w, h):
    side = 'W' if x == 0 else 'E' if x == w-1 else ''
    end = 'S' if y == 0 else 'N' if y == h-1 else ''
    if side and end:
        return 'CNR_'+end+side
    if side:
        return 'IO_'+side+str(y%2)+('_S' if y == 1 else '_N' if y == h-2 else '')
    if end:
        return 'IO_'+end+str(x%2)+('_W' if x == 1 else '_E' if x == w-2 else '')
    suffix = ('S' if y == 1 else 'N' if y == h-2 else '')+('W' if x == 1 else 'E' if x == w-2 else '')
    return 'CLB'+('_'+suffix if suffix else '')


def idle(tile):
    word = blank(tile)
    options = dict(MUX_X='F', MUX_Y='G', MUX_XQ='FFX', MUX_YQ='FFY', MUX_DX='F', MUX_DY='F',
                   MUX_H1='C1', MUX_DIN='C2', MUX_SR='C3', MUX_EC='C4', MUX_CIN='COUT_S',
                   CARRY_FPROP='CONST_0', CARRY_GPROP='CONST_1', CARRY_FGEN='CONST_OP2_ENABLE',
                   CARRY_ADDSUB='ADD', RAM_DIMS='_16X2', MUX_H0='G', MUX_H2='F',
                   MUX_I1='I', MUX_I2='I', IFF_D='I', MUX_OFF_D='O1', MUX_O='O1',
                   FFX_MODE='FF', FFY_MODE='FF', MUX_T='T', DRIVE='_12', OSC_CLK='CCLK',
                   SYNC_D='I', ADDRESS_LINES='_18', ISTD='TTL', OSTD='TTL', OMODE='CAP',
                   IO_ISTD='TTL', IO_OSTD='TTL', READCLK='CCLK', OSC_MUX_OUT0='F15',
                   OSC_MUX_OUT1='F15')
    for name, field in tile['fields'].items():
        attr = name.split('.')[-1]
        if attr in options:
            word = set_field(word, field, options[attr])
    for dst, field in tile['mux'].items():
        if dst.startswith('IMUX_IO_T['):
            word = set_field(word, field, 'TIE_0')
        elif dst.startswith('IMUX_HIO_T['):
            word = set_field(word, field, next(k for k in field[1] if k.startswith('IMUX_IO_T[')))
        elif dst.startswith('IMUX_IO_O1[') and 'TIE_0' in field[1]:
            word = set_field(word, field, 'TIE_0')
        elif dst.startswith('IMUX_TBUF_T['):
            word = set_field(word, field, 'TIE_1')
        elif 'off' in field[1]:
            word = set_field(word, field, 'off')
    return word


class Series4(Series3):
    series3 = False
    series4 = True
    def pad(self, pin):
        key, name = Fabric.pad(self, pin)
        if self.info['family'] == 'xc4000h':
            name = 'H'+name
        return key, name

    def __init__(self, db, part):
        self.info = db['parts'][part]
        db = db[self.info['family']]
        self.w, self.h = w, h = self.info['size']
        self.tiles, self.origin, self.base, self.extra = {}, {}, {}, []
        self.graph = defaultdict(list)
        self.regions = db['regions']
        self.connections = db['links']
        self.directions = {}
        for side in 'WESN':
            for wire in self.connections['PASS_'+side]:
                self.directions[wire] = side
        self.frames = 0
        mx, my = w//2, h//2
        self.xl = 'LLHC_CLB' in db['tiles']
        self.xv = self.info['family'] == 'xc4000xv'
        self.qx = (w+2)//4, 3*w//4
        self.qy = (h+2)//4, 3*h//4
        # Keys outside the grid identify separator rectangles. Keep the
        # physical column/row separately for cross-rectangle references.
        self.columns = [mx, *self.qx] if self.xl else [mx]
        self.rows = [my, *self.qy] if self.xl else [my]
        self.clock_tiles = {}
        for x in reversed(range(w)):
            self.height = 0
            for y in range(h):
                if y in self.rows:
                    if self.xl and y == my and not self.xv:
                        self.height += 2
                    key = x, h+self.rows.index(y)
                    edge = 'W' if x == 0 else 'E' if x == w-1 else ''
                    prefix = 'LLV' if not self.xl else 'LLVC' if y == my else 'LLVQ'
                    if edge and y != my:
                        edge = ('S' if y < my else 'N')+edge
                    kind = prefix+('_IO_'+edge if edge else '_CLB')
                    self.origin[key] = self.frames, self.height
                    self.tiles[key] = kind, db['tiles'][kind]
                    self.height += db['tiles'][kind]['h']
                kind = tile_name(x, y, w, h)
                if self.xl and x in (0, w-1) and 1 < y < h-2:
                    offset = int(x == w-1 and self.info.get('buff_large', False))
                    if y == self.qy[0]+offset:
                        kind += '_F1'
                    if y == self.qy[1]-1-offset:
                        kind += '_F0'
                tile = db['tiles'][kind]
                self.tiles[x, y] = kind, tile
                self.origin[x, y] = self.frames, self.height
                self.height += tile['h']
            self.frames += tile['w']
            if x in self.columns:
                prefix = 'LLH' if not self.xl else 'LLHC' if x == mx else 'LLHQ'
                for y in range(h):
                    suffix = ('IO_S' if not y else 'IO_N' if y == h-1 else 'CLB_S' if y == 1
                              else 'CLB_N' if y == h-2 and x != mx else 'CLB')
                    kind = prefix+'_'+suffix
                    key = w+self.columns.index(x), y
                    self.tiles[key] = kind, db['tiles'][kind]
                    self.origin[key] = self.frames, self.origin[x, y][1]
                self.frames += db['tiles'][kind]['w']
        if self.xl:
            for x in self.qx if self.xv else [mx]:
                for y in self.qy:
                    key = w+x, h+y
                    kind = 'CLKQ' if self.xv else 'CLKQC'
                    self.clock_tiles[key] = x, y
                    self.tiles[key] = kind, db['tiles'][kind]
                    self.origin[key] = 0, 0
        defaults, templates = {}, {}
        for key, (kind, tile) in self.tiles.items():
            x, y = key
            if kind not in templates:
                defaults[kind] = idle(tile)
                templates[kind] = list(self.arcs(tile))
            self.base[key] = defaults[kind]
            for i, (plane, a, b) in enumerate(tile['extra']):
                west = self.columns[x-w]-1 if x >= w else x-1
                neighbor = {'MAIN_S': (x, y-1), 'MAIN_N': (x, y+1), 'MAIN_E': (x+1, y),
                            'MAIN_W': (west, y), 'MAIN_SW': (west, y-1),
                            'LLH_S': (x, y-1), 'LLV_E': (x+1, y)}[plane]
                nt = self.tiles[neighbor][1]
                if a >= nt['w'] or b >= nt['h']:
                    raise ValueError(f'invalid rectangle reference {key} {plane} {a} {b}')
                self.extra.append((key, neighbor, a*nt['h']+b, tile['w']*tile['h']+i))
        self.templates = templates
        self.split_zero = set()
        if not self.xl:
            self.expand_graph(())

    def expand_graph(self, cells):
        # Keep the XL graph bounded on large dies. Include the perimeter,
        # splitters and routing channels through placed logic.
        self.graph.clear()
        cols = {x for (x, y), bel in cells}
        rows = {y for (x, y), bel in cells}
        for key, (kind, tile) in self.tiles.items():
            x, y = key
            if self.xl and kind == 'CLB' and x not in cols and y not in rows:
                continue
            nodes = {}
            for src, dst, mask, value in self.templates[kind]:
                if src not in nodes:
                    nodes[src] = self.wire(key, src)
                if dst not in nodes:
                    nodes[dst] = self.wire(key, dst)
                self.graph[nodes[src]].append((nodes[dst], key, mask, value))

    @staticmethod
    def arcs(tile):
        for src, dst, p, both in tile['switches']:
            mask, value = mask_value([p], 1) if p else (0, 0)
            yield src, dst, mask, value
            if both:
                yield dst, src, mask, value
        for dst, (pos, choices) in tile['mux'].items():
            if dst.startswith('IMUX_TBUF'):
                continue
            for src, v in choices.items():
                if src.startswith(('TIE_', 'off', 'OUT_IO_CLKIN')):
                    continue
                if dst.startswith(('S.GCLK', 'N.GCLK')) and 'BUFGLS' not in src:
                    continue
                if dst == 'IMUX_CLB_K' and not src.startswith('GCLK'):
                    continue
                yield src, dst, *mask_value(pos, v)

    def wire(self, key, name):
        x, y = key
        if key in self.clock_tiles:
            x, y = self.clock_tiles[key]
            if '.' in name:
                relative, name = name.split('.')
                x -= relative == 'W'
        elif '.' in name:
            relative, name = name.split('.')
            if x >= self.w:
                x = self.columns[x-self.w] - (relative == 'W')
            elif y >= self.h:
                y = self.rows[y-self.h] - (relative == 'S')
            else:
                dx, dy = {'CELL_N': (0, 1), 'CELL_E': (1, 0), 'CELL_S': (0, -1),
                          'CELL_W': (-1, 0)}[relative]
                x, y = x+dx, y+dy
        region = self.regions.get(name)
        if region == 'GLOBAL':
            return 0, 0, name
        if self.xl and region:
            def quarter(n, size, q):
                if n < size//2:
                    return 0 if n < q[0] else q[0]
                return q[1]-1 if n < q[1] else size-1
            if region == 'GCLK':
                return x, self.qy[y >= self.h//2], name
            if region == 'BUFGE_V':
                return x, 0, name
            if region == 'BUFGLS_H' and not self.xv:
                return self.w//2, y, name
            if region in ('LONG_H', 'BUFGLS_H') or (region == 'LONG_H_TBUF' and y in (0, self.h-1)):
                return quarter(x, self.w, self.qx), y, name
            if region == 'LONG_V':
                return x, quarter(y, self.h, self.qy), name
        if region == 'GCLK':
            return x, self.h//2, name
        if region in ('LONG_H', 'LONG_H_TBUF', 'DEC_H'):
            return (self.w-1 if x >= self.w//2 else 0), y, name
        if region in ('LONG_V', 'DEC_V'):
            return x, (self.h-1 if y >= self.h//2 else 0), name
        for _ in range(16):
            side = self.directions.get(name)
            if not side:
                break
            dx, dy = dict(W=(-1, 0), E=(1, 0), S=(0, -1), N=(0, 1))[side]
            if not (0 <= x+dx < self.w and 0 <= y+dy < self.h):
                reflect = self.connections.get(self.tiles[x, y][0], {}).get(name)
                if not reflect:
                    break
                name = reflect
                continue
            connector = 'PASS_'+side
            if side == 'W' and x == 1 and 0 < y < self.h-1:
                connector = 'PASS_CLB_W_W'
            if side == 'N' and y == self.h-2 and 0 < x < self.w-1:
                connector = 'PASS_CLB_N_N'
            name = self.connections[connector][name]
            x, y = x+dx, y+dy
        return x, y, name


def crc_byte(value):
    crc = value << 8
    for _ in range(8):
        crc = ((crc << 1) & 65535) ^ (0x8005 if crc & 32768 else 0)
    return crc


CRC_BYTES = tuple(map(crc_byte, range(256)))


def serial4(height, frames):
    length = 48+(height+5)*len(frames)
    aligned = (length+7)//8*8
    chunks = ['111111110010'+format(aligned+1, '024b')+'1111']
    crc = 0
    for i, frame in enumerate(frames):
        payload = format(frame, f'0{height}b')[::-1]
        width = 4
        if i == len(frames)-1:
            if payload[-7:] != '1111111':
                raise ValueError('configuration overlaps terminal CRC')
            payload = payload[:-7]
            width = 11
        # The first start bit feeds a one. The CRC enable bit repeats bit 0.
        feed = ('0'+payload) if i else ('1'+payload[0]*2+payload[2:])
        end = len(feed)//8*8
        for byte in int(feed[:end], 2).to_bytes(end//8, 'big'):
            crc = ((crc << 8) & 65535) ^ CRC_BYTES[(crc >> 8) ^ byte ^ 255]
        for b in feed[end:]:
            top = (crc >> 15) ^ (b == '0')
            crc = ((crc << 1) & 65535) ^ (0x8005 if top else 0)
        check = format(crc ^ 65535, '016b')[:width]
        crc = (crc << width) & 65535
        chunks.append('0'+payload+check)
    chunks.append('0'+'1'*(15+aligned-length))
    return int(''.join(chunks), 2).to_bytes(aligned//8+1, 'big')


def parse4(fabric, data):
    bits = ''.join(f'{b:08b}' for b in data)
    h = fabric.height
    length = (48+(h+5)*fabric.frames+7)//8*8
    if (len(bits) != length+8 or bits[:12] != '111111110010' or
            int(bits[12:36], 2) != length+1 or bits[36:40] != '1111' or bits[42] != '0'):
        raise ValueError('bad XC4000 header, count or CRC mode')
    crc = 0
    frames = []
    pos = 40
    for i in range(fabric.frames):
        packet = bits[pos:pos+h+5]
        if packet[0] != '0':
            raise ValueError('bad XC4000 start bit')
        for j, bit in enumerate(packet):
            if not i and j in (0, 2):
                bit = '1' if not j else packet[1]
            feedback = (crc >> 15) ^ (bit == '0')
            crc = ((crc*2) & 65535) ^ (32773*feedback)
        if crc & 15:
            raise ValueError(f'XC4000 frame {i} CRC mismatch')
        frames.append(int(packet[1:-4][::-1], 2))
        pos += h+5
    if crc & 2047 or bits[pos] != '0' or '0' in bits[pos+1:]:
        raise ValueError('bad XC4000 terminal CRC or postamble')
    frames[-1] |= 127 << (h-7)
    return frames

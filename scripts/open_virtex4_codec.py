# SPDX-License-Identifier: MPL-2.0
"""Virtex-4 packets and tile frames. Uses the common reflected CRC and ECC code."""
import struct
import gzip
import json
from pathlib import Path

from open_virtex5_codec import NOP, ecc, frame_crc, make_header, need, pack, part_field, read_header, regs_crc

PART = "XC4VLX25-FF668"
SYNC = bytes.fromhex("ffffffffaa995566")
LIMIT = 7 * 1024 * 1024
DB = json.loads(gzip.decompress((Path(__file__).resolve().parents[1] / "lib/open_virtex4.json.gz").read_bytes()))
DEFAULT = DB["chips"][PART.split("-")[0]]
WIDTH = dict(io=30, cfg=30, clblm=22, bram=20, dsp=21, gt=20, spine=3)
RAM_MASK = {8, 12, 14, 19, 21, 26, 27, 32, 35, 39, 41, 46, 48, 52, 55, 59, 61, 66, 68, 72, 74,
            79, 81, 86, 88, 92, 95, 99, 101, 106, 108, 112, 114, 119, 121, 126, 200, 204, 207, 211,
            213, 218, 220, 224, 227, 231, 233, 237, 240, 244, 247, 251, 253, 258, 260, 264, 266, 271,
            273, 277, 280, 284, 287, 291, 293, 298, 300, 304, 306, 311, 313, 318}
LOW = (1 << 640) - 1
MASK = (1 << 80) - 1


def blank(chip=DEFAULT):
    # Minor 19 defaults measured on both GT columns of all five GT-equipped FX dies.
    return {(x, base+dy): value << (19*80)
            for x, col in enumerate(chip["cols"]) if col == "gt"
            for base in range(0, chip["height"], 32) for dy, value in ((10, 0xc080), (18, 0x198))}


def layout(chip=DEFAULT):
    cols, center = chip["cols"], chip["center"]
    for block in range(3):
        for r in [*range(center, chip["regs"]), *reversed(range(center))]:
            columns = [x for x, kind in enumerate(cols) if (kind == "bram") == bool(block)]
            if not block:
                columns.insert(columns.index(cols.index("cfg")) + 1, len(cols))
            for major, x in enumerate(columns):
                rel = r-center
                far = (rel < 0) << 22 | block << 19 | (rel if rel >= 0 else ~rel) << 14 | major << 6
                if block == 2:
                    yield len(cols)+1+major, r, 64, far
                else:
                    yield x, r, WIDTH["spine" if x == len(cols) else cols[x]], far
            yield None, r, 2, None


def flip(data, r, chip):
    return int(f"{data:01280b}"[::-1], 2) if r < chip["center"] and data else data


def words(data, hclk, r, chip):
    data = flip(data, r, chip)
    full = (data & LOW) | hclk << 640 | (data >> 640) << 672
    return [full >> (32 * j) & 0xffffffff for j in range(41)]


def parity(data, hclk, x, r, m, chip):
    # The DRP and memory masks apply in logical row order, before the bottom flip.
    cols = chip["cols"]
    if x > len(cols):
        data = 0
    elif x < len(cols) and cols[x] == "bram" and m == 19:
        for j in range(4):
            for bit in RAM_MASK:
                data &= ~(1 << (320*j + bit))
    elif x == cols.index("cfg"):
        if m in (19, 20, 21, 24, 25, 26, 27, 28):
            for y in chip["sysmon"]:
                if y//16 == r:
                    data &= ~(LOW << ((y%16)*80))
        if m in (19, 20):
            for j in range(0, 1280, 20):
                if (r * 16 + j // 320 * 4) in chip["dcm"] and data >> (j + 18) & 1:
                    data &= ~(0xffff << (j + 1))
    return ecc(words(data, hclk, r, chip))


def frames(tiles, chip=DEFAULT):
    payload = bytearray()
    for x, r, width, far in layout(chip):
        if x is None:
            payload.extend(bytes(328))
            continue
        rows = [tiles.get((x, r*16+j), 0) for j in range(16)]
        h = tiles.get((x, chip["height"]+r), 0)
        if not h and not any(rows):
            payload.extend(bytes(164*width))
            continue
        for m in range(width):
            v = sum((a >> (m*80) & MASK) << (j*80) for j, a in enumerate(rows))
            middle = h >> (m * 32) & 0xffffffff
            if v or middle:
                payload.extend(pack(words(v, middle | parity(v, middle, x, r, m, chip), r, chip)))
            else:
                payload.extend(bytes(164))
    return payload


def unpack(data, chip):
    tiles = {}
    i = 0
    for x, r, width, far in layout(chip):
        if data[i:i+164*width] == bytes(164*width):
            i += 164*width
            continue
        for m in range(width):
            row = struct.unpack_from(">41I", data, i)
            i += 164
            if not any(row):
                continue
            need(x is not None, "nonzero padding")
            h = row[20] & ~4095
            v = flip(sum(w << (32*j) for j, w in enumerate(row[:20] + row[21:])), r, chip)
            need(parity(v, h, x, r, m, chip) == row[20] & 4095, f"ECC mismatch at FAR {far+m:x}")
            if h:
                tiles[x, chip["height"]+r] = tiles.get((x, chip["height"]+r), 0) | h << (m*32)
            for j in range(16):
                segment = v >> (80*j) & MASK
                if segment:
                    xy = x, r*16+j
                    tiles[xy] = tiles.get(xy, 0) | segment << (80*m)
    return tiles


def packets(data, debug, chip):
    head = [NOP, 0x30008001, 7, NOP, NOP, 0x30012001, 0x43fe5 if debug else 0x435e5,
            0x30018001, chip["id"], 0x30008001, 9, NOP, 0x3000c001, 0x600, 0x3000a001, 0x600]
    head += [NOP] * 1150 + [0x3000c001, 0x600, 0x3000a001, 0, 0x30008001, 0, NOP,
                            0x30002001, 0, 0x30008001, 1, NOP]
    tail = [0x30008001, 10, NOP, 0x30008001, 3] + [NOP] * 100
    tail += [0x30008001, 10, NOP, 0x30008001, 0, NOP, 0x30002001, chip["park"], 0x30008001, 5, NOP,
             0x3000c001, 0, 0x3000a001, 0]
    c = frame_crc(regs_crc(head), data)
    payload = bytearray(SYNC)
    if debug:
        head[1:1] = [0x30010001, 0]
        payload.extend(pack(head))
        i = 0
        for x, r, width, far in layout(chip):
            for m in range(width):
                if x is not None:
                    payload.extend(pack([0x30004029]))
                payload.extend(data[i:i+164])
                i += 164
                if x is not None:
                    payload.extend(pack([0x30010001, far+m]))
    else:
        payload.extend(pack(head + [0x30004000, 0x50000000 | (len(data)//4)]))
        payload.extend(data)
    payload.extend(pack([0x30000001, c] + tail + [0x30000001, regs_crc(tail), 0x30008001, 13] + [NOP]*16))
    return payload


def header(name, size, part=PART):
    return make_header((name + ".ncd", part_field(part), "2000/01/01", "00:00:00"), size)


def encode(tiles, name, part=PART):
    chip = DB["chips"][part.split("-")[0]]
    data = packets(frames(tiles, chip), False, chip)
    return header(name, len(data), part) + data


def decode(raw, name=None, debug=False, part=PART):
    chip = DB["chips"][part.split("-")[0]]
    count = sum(w for _, _, w, _ in layout(chip))
    need(len(raw) <= LIMIT, "Virtex-4 image exceeds 7 MiB")
    start = read_header(raw, part)
    need(raw[start:start+len(SYNC)] == SYNC, "invalid sync")
    if name is not None:
        need(raw[:start] == header(name, len(raw)-start, part), "wrong design header")
    if debug:
        pos = raw.find(pack([0x30004029]), start)
        need(pos > 0, "missing FDRI")
        data = bytearray()
        for x, _, width, far in layout(chip):
            for m in range(width):
                if x is not None:
                    pos += 4
                data.extend(raw[pos:pos+164])
                pos += 164 + (8 if x is not None else 0)
    else:
        pos = raw.find(pack([0x30004000, 0x50000000 | (count*41)]), start)
        need(pos > 0, "wrong FDRI")
        data = raw[pos+8:pos+8+count*164]
    need(len(data) == count*164, "truncated frames")
    tiles = unpack(data, chip)
    need(raw[start:] == packets(frames(tiles, chip), debug, chip), "bad packet, FAR or CRC")
    return tiles

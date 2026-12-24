# SPDX-License-Identifier: MPL-2.0
"""Uncompressed Virtex-6 packets, frame addresses, ECC and sparse tile readback.

See Project Combine public/{virtex4/src/expand/virtex6,xilinx-bitstream/src/{parse,packet}}.rs.
The block mapper interprets the separate BRAM columns. HCLK rows follow the top row.
"""
import gzip
import json
from pathlib import Path
import struct

PART = "XC6VLX240T-FF1156"
LIMIT = 32 * 1024 * 1024
DB = json.loads(gzip.decompress((Path(__file__).resolve().parents[1] / "lib/open_virtex6.json.gz").read_bytes()))
WIDTH = dict(io=44, cfg=38, bram=28, dsp=28, clbll=36, clblm=36, gt=30)
HEADER = bytes.fromhex("00090ff00ff00ff00ff0000001")
SYNC = b"\xff" * 32 + bytes.fromhex("000000bb11220044ffffffffffffffffaa995566")
NOP = 0x20000000
DEFAULT = DB["chips"][PART.split("-")[0]]
ZERO = bytes(324)
# Mode bits of the four LUTs that can also work as RAM or shift register.
# Their contents are bits 0 to 15, 16 to 31, 32 to 47 and 48 to 63 of minors 32 to 35.
RAMMODE = [sum(1 << bit for bit in DB["bel"]["clblm.SLICE[0]"][1][lut + "RAMMODE"][0]) for lut in "ABCD"]


def need(condition, message):
    if not condition:
        raise ValueError(message)


def layout(chip=DEFAULT):
    cols, center = chip["cols"], chip["center"]
    for block in range(2):
        for r in [*range(center, chip["regs"]), *reversed(range(center))]:
            major = 0
            for x, kind in enumerate(cols):
                if block and kind != "bram":
                    continue
                width = 128 if block else WIDTH[kind]
                rel = r-center
                far = block << 21 | (rel < 0) << 20 | (rel if rel >= 0 else ~rel) << 15 | major << 7
                yield x, r, width, far
                major += 1
            yield None, r, 2, None


def word_count(chip):
    return 81 * sum(w for _, _, w, _ in layout(chip))


def blank(chip=DEFAULT):
    return {(x, chip["height"] + r): 1 << (41*32 + 31)
            for x, col in enumerate(chip["cols"]) if col == "io" for r in range(chip["regs"])}


def shift(v, n):
    for _ in range(n):
        v = (v >> 1) ^ (0x82F63B78 if v & 1 else 0)
    return v


T = [shift(i, 8) for i in range(256)]
S = [shift(i, 5) for i in range(32)]


def crc(c, reg, words):
    for w in words:
        c ^= w
        for _ in range(4):
            c = c >> 8 ^ T[c & 255]
        c = c >> 5 ^ S[(c ^ reg) & 31]
    return c


# For a fixed 81-word zero frame the CRC update is affine over GF(2).
# Tabulate the contribution of each incoming byte and the register address.
def transition(step):
    base = step(0)
    basis = [step(1 << i) ^ base for i in range(32)]

    def contribution(value, offset):
        c = 0
        for i in range(8):
            if value >> i & 1:
                c ^= basis[offset + i]
        return c

    a, b, c, d = [[contribution(v, off) for v in range(256)] for off in range(0, 32, 8)]
    return lambda x: base ^ a[x & 255] ^ b[x >> 8 & 255] ^ c[x >> 16 & 255] ^ d[x >> 24]


empty_frame = transition(lambda x: crc(x, 2, [0]*81))
EMPTY_RUN = ZERO * 32


def advance_run(c):
    for _ in range(32):
        c = empty_frame(c)
    return c


empty_run = transition(advance_run)


def frame_crc(c, data):
    need(len(data) % 324 == 0, "partial FDRI frame")
    if isinstance(data, memoryview):
        data = data.tobytes()
    for start in range(0, len(data), len(EMPTY_RUN)):
        chunk = data[start:start+len(EMPTY_RUN)]
        if chunk == EMPTY_RUN:
            c = empty_run(c)
            continue
        for i in range(0, len(chunk), 324):
            frame = chunk[i:i+324]
            if frame == ZERO:
                c = empty_frame(c)
            else:
                c = crc(c, 2, struct.unpack(">81I", frame))
    return c


def mask(chip, x, r, m, h):
    """DRP write enables mask only their associated halves during ECC."""
    kind = chip["cols"][x]
    if kind == "gt" and m in (28, 29):
        minor = 24
    elif kind == "cfg" and m in (26, 27):
        minor = 24
    elif kind == "cfg" and m in (34, 35) and r == chip["center"]:
        minor = 23
    elif kind == "bram" and m in (26, 27) and any(
            x == end-1 and bottom == r*40 and top-bottom == 20 for _, end, bottom, top in chip["holes"]):
        minor = 24
    else:
        return ()
    skip = set()
    for half in (0, 1):
        if half and kind == "bram":
            continue
        ctrl = minor if minor == 23 else minor + half
        if h >> (32*ctrl + 13) & 1:
            start = half*41
            n = 4 if kind == "cfg" and minor == 24 else 0
            skip.update(range(start+n, start+40-n))
    return skip


def static(words, chip, tiles, x, r, m):
    """Memory changes while the device runs, so the ECC counts LUTs in RAM or shift register mode as zero."""
    if chip["cols"][x] != "clblm" or m < 32:
        return words
    result = list(words)
    for j, word in enumerate(words):
        if j == 40 or not word:
            continue
        pos = j - (j > 40)
        tile = tiles.get((x, 40*r + pos//2), 0)
        for half in range(2):
            if tile & RAMMODE[pos % 2 * 2 + half]:
                result[j] &= ~(0xffff << 16*half)
    return result


def ecc(words, skip=()):
    code = 0
    for j, w in enumerate(words):
        if j in skip:
            continue
        if j == 40:
            w &= ~8191
        while w:
            i = j * 32 + (w & -w).bit_length() - 1
            w &= w - 1
            code ^= 0x1000 | (i + (0x5C0 if i < 576 else 0x5E0))
    return code ^ (((code & 4095).bit_count() & 1) << 12)


def encode_frames(tiles, chip=DEFAULT):
    data = bytearray(4 * word_count(chip))
    # Jump over untouched columns and row pads in the zero-filled buffer.
    active = {(x, y//40 if y < chip["height"] else y-chip["height"])
              for x, y in tiles if x != "bram"}
    offset = 0
    for x, r, width, far in layout(chip):
        start = offset
        offset += 324 * width
        if x is not None and far >> 21:
            if ("bram", far) in tiles:
                data[start:offset] = tiles["bram", far]
            continue
        if (x, r) not in active:
            continue
        rows = [(y, tiles.get((x, 40 * r + y), 0)) for y in range(40)]
        h = tiles.get((x, chip["height"] + r), 0)
        frames = [[0] * 81 for _ in range(width)]
        for y, value in rows:
            j = 2 * y + (y >= 20)
            while value:
                m = ((value & -value).bit_length() - 1) // 64
                need(m < width, "bit outside frame geometry")
                pair = value >> (m * 64) & ((1 << 64) - 1)
                frames[m][j:j + 2] = pair & 0xffffffff, pair >> 32
                value ^= pair << (m * 64)
        for m, words in enumerate(frames):
            words[40] = h >> (m * 32) & 0xffffffff
            if any(words):
                words[40] |= ecc(static(words, chip, tiles, x, r, m), mask(chip, x, r, m, h))
                struct.pack_into(">81I", data, start + 324*m, *words)
    need(len(data) == word_count(chip) * 4, "frame count")
    return data


def decode_frames(data, chip=DEFAULT):
    tiles = {}
    offset = 0
    for x, r, width, far in layout(chip):
        bram = x is not None and far >> 21
        if bram:
            payload = bytes(data[offset:offset+324*width])
            if payload != bytes(len(payload)):
                tiles["bram", far] = payload
            else:
                offset += len(payload)
                continue
        for m in range(width):
            frame = data[offset:offset + 324]
            offset += 324
            if frame == ZERO:
                continue
            need(x is not None, "nonzero padding")
            words = struct.unpack(">81I", frame)
            h = tiles.get((x, chip["height"] + r), 0)
            # Block RAM contents also change at run time. Their frames carry no ECC.
            code = 0 if bram else ecc(static(words, chip, tiles, x, r, m), mask(chip, x, r, m, h))
            need(code == words[40] & 8191, f"bad frame ECC at FAR {far + m:08x}")
            if bram:
                continue
            for j, word in enumerate(words):
                if j == 40:
                    word &= ~8191
                    y, bit = chip["height"] + r, m * 32
                else:
                    pos = j - (j > 40)
                    y, bit = r * 40 + pos // 2, m * 64 + pos % 2 * 32
                if word:
                    tiles[x, y] = tiles.get((x, y), 0) | word << bit
    need(offset == len(data), "wrong FDRI length")
    return tiles


def packet_words(debug=False, chip=DEFAULT, legacy=False):
    # The COR0 setting follows the published ML605 images.
    head = [NOP, 0x30020001, 0, 0x30008001, 0, NOP, 0x30008001, 7, NOP, NOP,
            0x30022001, 0, 0x30026001, 0, 0x30012001, 0x3fe5 if debug or legacy else 0x02003fe5,
            0x3001c001, 0, 0x30018001, chip["id"], 0x30008001, 9, NOP,
            0x3000c001, 1, 0x3000a001, 0x101, 0x3000c001, 0, 0x30030001, 0]
    head += [NOP] * 8 + [0x30002001, 0, 0x30008001, 1, NOP]
    tail = [NOP, NOP, 0x30008001, 10, NOP, 0x30008001, 3] + [NOP] * 100
    tail += [0x30008001, 5, NOP, 0x30002001, chip["park"], 0x3000c001, 0x101, 0x3000a001, 0x101]
    return head, tail


def regs_crc(words):
    it = iter(words)
    c = 0
    for h in it:
        if h != NOP:
            reg, v = h >> 13 & 31, next(it)
            c = 0 if (reg, v) == (4, 7) else crc(c, reg, (v,))
    return c


def pack(words):
    return struct.pack(f">{len(words)}I", *words)


def body(data, debug=False, chip=DEFAULT, legacy=False):
    head, tail = packet_words(debug, chip, legacy)
    c = frame_crc(regs_crc(head), data)
    result = bytearray(SYNC)
    if debug:
        head[1:1] = [0x30010001, 0]
        result.extend(pack(head))
        i = 0
        for _, _, width, far in layout(chip):
            for m in range(width):
                if far is not None:
                    result.extend(pack([0x30004051]))
                result.extend(data[i:i + 324])
                i += 324
                if far is not None:
                    result.extend(pack([0x30010001, far + m]))
    else:
        result.extend(pack(head + [0x30004000, 0x50000000 | word_count(chip)]))
        result.extend(data)
    result.extend(pack([0x30000001, c] + tail + [0x30000001, regs_crc(tail), NOP, NOP, 0x30008001, 13] + [NOP] * 400))
    return result


def make_header(fields, size):
    raw = HEADER
    for k, v in zip(b"abcd", fields):
        need(len(v) < 65535, "oversized header field")
        raw += struct.pack(">BH", k, len(v) + 1) + v.encode("ascii") + b"\0"
    return raw + b"e" + pack([size])


def part_field(part):
    return part[2:].lower().replace("-", "")


def read_header(raw, part):
    need(raw.startswith(HEADER), "bad bit header")
    i = len(HEADER)
    fields = []
    for tag in b"abcd":
        need(i + 3 <= len(raw) and raw[i] == tag, "missing header field")
        n = int.from_bytes(raw[i+1:i+3], "big")
        i += 3
        need(n > 1 and i+n <= len(raw) and raw[i+n-1] == 0, "invalid header string")
        fields.append(raw[i:i+n-1].decode("ascii"))
        i += n
    i += 5
    need(i < len(raw) and fields[1] == part_field(part), "wrong device or package")
    need(raw[:i] == make_header(fields, len(raw)-i), "incorrect payload length")
    return i


def header(name, size, part=PART):
    return make_header((name + ".ncd;UserID=0xFFFFFFFF", part_field(part), "2000/01/01", "00:00:00"), size)


def encode(tiles, name, part=PART):
    chip = DB["chips"][part.split("-")[0]]
    payload = body(encode_frames(tiles, chip), chip=chip)
    return header(name, len(payload), part) + payload


def decode(raw, name=None, debug=False, part=PART, legacy=False):
    chip = DB["chips"][part.split("-")[0]]
    need(len(raw) <= LIMIT, "image exceeds 32 MiB")
    start = read_header(raw, part)
    need(raw[start:start+len(SYNC)] == SYNC, "bad sync")
    if name is not None:
        need(raw[:start] == header(name, len(raw) - start, part), "unexpected header")
    pos = start + len(SYNC)
    data = bytearray()
    checks = 0
    c = 0
    reg = None
    while pos < len(raw):
        need(pos + 4 <= len(raw), "truncated header")
        h, = struct.unpack_from(">I", raw, pos)
        pos += 4
        if h == NOP:
            continue
        if h >> 27 == 6:
            reg, n = h >> 13 & 31, h & 2047
        elif h >> 27 == 10 and reg == 2:
            n = h & 0x7ffffff
        elif debug and h == 0:
            # ISE debug streams omit the FDRI header on the two row pads.
            pos -= 4
            reg, n = 2, 162
        else:
            raise ValueError("invalid packet")
        need(pos + n * 4 <= len(raw), "truncated packet")
        buf = memoryview(raw)[pos:pos+n*4]
        pos += n * 4
        if reg == 2:
            data.extend(buf)
        elif reg == 0:
            need(buf == pack([c]), "bad packet CRC")
            checks += 1
        if reg == 2:
            c = frame_crc(c, buf)
        elif reg != 8:
            c = crc(c, reg, (w for w, in struct.iter_unpack(">I", buf)))
        if reg == 4 and buf == pack([7]):
            c = 0
    need(checks == 2 and len(data) == word_count(chip) * 4, "missing checksum or frames")
    tiles = decode_frames(data, chip)
    need(raw[start:] == body(encode_frames(tiles, chip), debug, chip, legacy), "unexpected packet, FAR or tile encoding")
    return tiles

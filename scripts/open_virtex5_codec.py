# SPDX-License-Identifier: MPL-2.0
"""Uncompressed Virtex-5 packets, frame addresses, ECC and sparse tile readback.

See Project Combine public/{virtex4/src/expand/virtex5,xilinx-bitstream/src/{parse,packet}}.rs.
Block RAM data columns use a separate address space. The spine follows the last column, HCLK rows follow the top row.
"""
import gzip
import json
from pathlib import Path
import struct

PART = "XC5VLX110T-FF1136"
LIMIT = 12 * 1024 * 1024
DB = json.loads(gzip.decompress((Path(__file__).resolve().parents[1] / "lib/open_virtex5.json.gz").read_bytes()))
WIDTH = dict(io=54, cfg=54, bram=30, dsp=28, clbll=36, clblm=36, gt=32, spine=4)
HEADER = bytes.fromhex("00090ff00ff00ff00ff0000001")
SYNC = b"\xff" * 32 + bytes.fromhex("000000bb11220044ffffffffffffffffaa995566")
NOP = 0x20000000
DEFAULT = DB["chips"][PART.split("-")[0]]
ZERO = bytes(164)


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
                for col in ([x, len(cols)] if kind == "cfg" else [x]):
                    width = 128 if block else WIDTH["spine" if col == len(cols) else kind]
                    rel = r-center
                    far = block << 21 | (rel < 0) << 20 | (rel if rel >= 0 else ~rel) << 15 | major << 7
                    yield col, r, width, far
                    major += 1
            yield None, r, 2, None


def word_count(chip):
    return 41 * sum(w for _, _, w, _ in layout(chip))


def blank(chip=DEFAULT):
    # DATAIN on every I/O pair, excluding configuration and CMT holes.
    return {(x, y): ((1 << 63) | 1) << (31 * 64)
            for x, col in enumerate(chip["cols"]) if col in ("io", "cfg")
            for y in range(chip["height"])
            if col == "io" or 10 <= abs(y-chip["mid"]+0.5) < 30 or abs(y-chip["mid"]+0.5) >= 60}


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


# For a fixed 41-word zero frame the CRC update is affine over GF(2).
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


empty_frame = transition(lambda x: crc(x, 2, [0]*41))
EMPTY_RUN = ZERO * 32


def advance_run(c):
    for _ in range(32):
        c = empty_frame(c)
    return c


empty_run = transition(advance_run)


def frame_crc(c, data):
    need(len(data) % 164 == 0, "partial FDRI frame")
    if isinstance(data, memoryview):
        data = data.tobytes()
    for start in range(0, len(data), len(EMPTY_RUN)):
        chunk = data[start:start+len(EMPTY_RUN)]
        if chunk == EMPTY_RUN:
            c = empty_run(c)
            continue
        for i in range(0, len(chunk), 164):
            frame = chunk[i:i+164]
            if frame == ZERO:
                c = empty_frame(c)
            else:
                c = crc(c, 2, struct.unpack(">41I", frame))
    return c


def ecc(words):
    code = 0
    for j, w in enumerate(words):
        if j == 20:
            w &= ~4095
        while w:
            i = j * 32 + (w & -w).bit_length() - 1
            w &= w - 1
            code ^= 0x800 | (i + (0x2C0 if i < 320 else 0x2E0))
    return code ^ (((code & 2047).bit_count() & 1) << 11)


RAM_MASKS = [sum(1 << b for b in DB["bel"]["clblm.SLICE[0]"][1][k+"RAMMODE"][0])
             for k in "ABCD"]


def frame_ecc(words, chip, tiles, x, r, m):
    if x >= len(chip["cols"]):
        return ecc(words)
    kind = chip["cols"][x]
    if kind == "clblm" and 32 <= m < 36:
        words = list(words)
        for j, w in enumerate(words):
            if w and j != 20:
                pos = j - (j > 20)
                tile = tiles.get((x, 20*r + pos//2), 0)
                for half in range(2):
                    if tile & RAM_MASKS[pos % 2 * 2 + half]:
                        words[j] &= ~(0xffff << (16*half))
    elif kind == "cfg" and 28 <= m <= 31:
        h = tiles.get((x, chip["height"]+r), 0)
        if h >> (27*32+15) & 1:
            words = list(words)
            rel = r-chip["center"]
            if rel == 0 or m < 30 and rel in (-3, -2, 2):
                words[:20] = [0]*20
            if m < 30 and rel in (-3, 1, 2):
                words[21:] = [0]*20
    elif kind == "gt" and m in (30, 31) and tiles.get((x, chip["height"]+r), 0) >> (28*32+12) & 1:
        words = [0]*20 + [words[20]] + [0]*20
    return ecc(words)


def encode_frames(tiles, chip=DEFAULT):
    # Match the Virtex-6 sparse writer. Most columns of a small build are empty.
    data = bytearray(4 * word_count(chip))
    active = {(x, y//20 if y < chip["height"] else y-chip["height"])
              for x, y in tiles if x != "bram"}
    offset = 0
    for x, r, width, far in layout(chip):
        start = offset
        offset += 164 * width
        if x is not None and far >> 21:
            if ("bram", far) in tiles:
                data[start:offset] = tiles["bram", far]
            continue
        if (x, r) not in active:
            continue
        rows = [(y, tiles.get((x, 20 * r + y), 0)) for y in range(20)]
        h = tiles.get((x, chip["height"] + r), 0)
        frames = [[0] * 41 for _ in range(width)]
        for y, value in rows:
            j = 2 * y + (y >= 10)
            while value:
                m = ((value & -value).bit_length() - 1) // 64
                need(m < width, "bit outside frame geometry")
                pair = value >> (m * 64) & ((1 << 64) - 1)
                frames[m][j:j + 2] = pair & 0xffffffff, pair >> 32
                value ^= pair << (m * 64)
        for m, words in enumerate(frames):
            words[20] = h >> (m * 32) & 0xffffffff
            if any(words):
                words[20] |= frame_ecc(words, chip, tiles, x, r, m)
                struct.pack_into(">41I", data, start+164*m, *words)
    need(len(data) == word_count(chip) * 4, "frame count")
    return data


def decode_frames(data, chip=DEFAULT):
    tiles = {}
    offset = 0
    for x, r, width, far in layout(chip):
        if x is not None and far >> 21:
            payload = bytes(data[offset:offset+164*width])
            need(len(payload) == 164*width, "truncated block RAM column")
            offset += len(payload)
            if payload != bytes(len(payload)):
                need(all(payload[j+80:j+84] == bytes(4) for j in range(0, len(payload), 164)),
                     "nonzero BRAM center word")
                tiles["bram", far] = payload
            continue
        if data[offset:offset+164*width] == bytes(164*width):
            offset += 164*width
            continue
        for m in range(width):
            frame = data[offset:offset + 164]
            offset += 164
            if frame == ZERO:
                continue
            need(x is not None, "nonzero padding")
            words = struct.unpack(">41I", frame)
            need(frame_ecc(words, chip, tiles, x, r, m) == words[20] & 4095, f"bad frame ECC at FAR {far + m:08x}")
            for j, word in enumerate(words):
                if j == 20:
                    word &= ~4095
                    y, bit = chip["height"] + r, m * 32
                else:
                    pos = j - (j > 20)
                    y, bit = r * 20 + pos // 2, m * 64 + pos % 2 * 32
                if word:
                    tiles[x, y] = tiles.get((x, y), 0) | word << bit
    need(offset == len(data), "wrong FDRI length")
    return tiles


def packet_words(debug=False, chip=DEFAULT):
    # The COR0 setting follows the published blink and loopback images.
    head = [NOP, 0x30020001, 0, 0x30008001, 0, NOP, 0x30008001, 7, NOP, NOP,
            0x30022001, 0, 0x30026001, 0, 0x30012001, 0x3fe5 if debug else 0x02003fe5,
            0x3001c001, 0, 0x30018001, chip["id"], 0x30008001, 9, NOP,
            0x3000c001, 0x400000, 0x3000a001, 0x400000, 0x3000c001, 0, 0x30030001, 0]
    head += [NOP] * 8 + [0x30002001, 0, 0x30008001, 1, NOP]
    tail = [0x30008001, 10, NOP, 0x30008001, 3] + [NOP] * 100 + [0x30008001, 10] + [NOP] * 30
    tail += [0x30008001, 5, NOP, 0x30002001, chip["park"], 0x3000c001, 0x400000, 0x3000a001, 0x400000]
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


def body(data, debug=False, chip=DEFAULT):
    head, tail = packet_words(debug, chip)
    c = frame_crc(regs_crc(head), data)
    result = bytearray(SYNC)
    if debug:
        head[1:1] = [0x30010001, 0]
        result.extend(pack(head))
        i = 0
        for _, _, width, far in layout(chip):
            for m in range(width):
                if far is not None:
                    result.extend(pack([0x30004029]))
                result.extend(data[i:i + 164])
                i += 164
                if far is not None:
                    result.extend(pack([0x30010001, far + m]))
    else:
        result.extend(pack(head + [0x30004000, 0x50000000 | word_count(chip)]))
        result.extend(data)
    result.extend(pack([0x30000001, c] + tail + [0x30000001, regs_crc(tail), 0x30008001, 13] + [NOP] * 61))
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


def decode(raw, name=None, debug=False, part=PART):
    chip = DB["chips"][part.split("-")[0]]
    need(len(raw) <= LIMIT, "image exceeds 12 MiB")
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
            reg, n = 2, 82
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
    need(raw[start:] == body(encode_frames(tiles, chip), debug, chip), "unexpected packet, FAR or tile encoding")
    return tiles

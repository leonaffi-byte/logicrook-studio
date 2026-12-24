# SPDX-License-Identifier: MPL-2.0
"""Single-die uncompressed Virtex-7 configuration streams (UG470)."""
import gzip
import json
from pathlib import Path
import re
import struct

from open_virtex6_codec import SYNC, NOP, crc, header, make_header, need, pack, read_header, regs_crc, transition

PART = "XC7VX690T-FFG1761"
LIMIT = 64 * 1024 * 1024
DB = json.loads(gzip.decompress((Path(__file__).resolve().parents[1] / "lib/open_virtex7.json.gz").read_bytes()))
WIDTH = dict(io=42, cfg=30, clk=30, cmt=30, bram=28, dsp=28, clbll=36, clblm=36, gt=32)
DEFAULT = DB["chips"]["XC7VX690T"]
ZERO = bytes(404)
# Mode bits of the four LUTs that can also work as RAM or shift register.
# Their contents are bits 0 to 15, 16 to 31, 32 to 47 and 48 to 63 of minors 32 to 35.
RAMMODE = [sum(1 << bit for bit in DB["bel"]["clblm.SLICE[0]"][1][lut + "RAMMODE"][0]) for lut in "ABCD"]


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
                far = block << 23 | (rel < 0) << 22 | (rel if rel >= 0 else ~rel) << 17 | major << 7
                yield x, r, width, far
                major += 1
            yield None, r, 2, None


def word_count(chip):
    return 101 * sum(w for _, _, w, _ in layout(chip))


empty_frame = transition(lambda x: crc(x, 2, [0]*101))
EMPTY_RUN = ZERO * 32


def advance_run(c):
    for _ in range(32):
        c = empty_frame(c)
    return c


empty_run = transition(advance_run)


def frame_crc(c, data):
    need(len(data) % 404 == 0, "partial FDRI frame")
    if isinstance(data, memoryview):
        data = data.tobytes()
    for start in range(0, len(data), len(EMPTY_RUN)):
        chunk = data[start:start+len(EMPTY_RUN)]
        if chunk == EMPTY_RUN:
            c = empty_run(c)
            continue
        for i in range(0, len(chunk), 404):
            frame = chunk[i:i+404]
            if frame == ZERO:
                c = empty_frame(c)
            else:
                c = crc(c, 2, struct.unpack(">101I", frame))
    return c


def mask(chip, tiles, x, r, m, h):
    """DRP write enables exclude only their corresponding half frames."""
    if m < 28 or m > 31:
        return ()
    kind = chip["cols"][x]
    halves = []
    if kind in ("gt", "cmt"):
        halves = [0, 1]
    elif kind == "cfg" and r == chip["center"]:
        halves = [1]
    elif m < 30:
        for left, right, bottom, top in chip["holes"][1:]:
            if top-bottom == 50 and x == left+4:
                if r in (bottom//50, top//50):
                    halves = [int(r == bottom//50)]
            elif top-bottom == 25 and bottom == r*50:
                if x == left and x > chip["cols"].index("cfg"):
                    halves = [0]
                elif x == left+3 and x < chip["cols"].index("cfg"):
                    halves = [0]
                    h = tiles.get((left, chip["height"]+r), 0)
    skip = set()
    for half in halves:
        if (h >> (32*(24+half)+13)) & 1:
            start = 51*half
            skip.update(range(start + (2 if kind == "cmt" and not half else 0),
                              start + (48 if kind == "cmt" and half else 50)))
    return skip


def static(words, chip, tiles, x, r, m):
    """Memory changes while the device runs, so the ECC counts LUTs in RAM or shift register mode as zero."""
    if chip["cols"][x] != "clblm" or m < 32:
        return words
    result = list(words)
    for j, word in enumerate(words):
        if j == 50 or not word:
            continue
        pos = j - (j > 50)
        tile = tiles.get((x, 50*r + pos//2), 0)
        for half in range(2):
            if tile & RAMMODE[pos % 2 * 2 + half]:
                result[j] &= ~(0xffff << 16*half)
    return result


def ecc(words, skip=()):
    code = 0
    for j, w in enumerate(words):
        if j in skip:
            continue
        if j == 50:
            w &= ~8191
        while w:
            i = j * 32 + (w & -w).bit_length() - 1
            w &= w - 1
            code ^= 0x1000 | (i + (0x320 if i < 224 else 0x340 if i < 1216 else 0x360))
    return code ^ (((code & 4095).bit_count() & 1) << 12)


def encode_frames(tiles, chip=DEFAULT):
    data = bytearray(4 * word_count(chip))
    # Jump over untouched columns and row pads in the zero-filled buffer.
    active = {(x, y//50 if y < chip["height"] else y-chip["height"])
              for x, y in tiles if x != "bram"}
    offset = 0
    for x, r, width, far in layout(chip):
        start = offset
        offset += 404 * width
        if x is not None and far >> 23:
            if ("bram", far) in tiles:
                data[start:offset] = tiles["bram", far]
            continue
        if (x, r) not in active:
            continue
        rows = [(y, tiles.get((x, 50 * r + y), 0)) for y in range(50)]
        h = tiles.get((x, chip["height"] + r), 0)
        frames = [[0] * 101 for _ in range(width)]
        for y, value in rows:
            j = 2 * y + (y >= 25)
            while value:
                m = ((value & -value).bit_length() - 1) // 64
                need(m < width, "bit outside frame geometry")
                pair = value >> (m * 64) & ((1 << 64) - 1)
                frames[m][j:j + 2] = pair & 0xffffffff, pair >> 32
                value ^= pair << (m * 64)
        for m, words in enumerate(frames):
            words[50] = h >> (m * 32) & 0xffffffff
            if any(words):
                words[50] |= ecc(static(words, chip, tiles, x, r, m), mask(chip, tiles, x, r, m, h))
                struct.pack_into(">101I", data, start + 404*m, *words)
    need(len(data) == word_count(chip) * 4, "frame count")
    return data


def decode_frames(data, chip=DEFAULT):
    need(len(data) == 4*word_count(chip), "wrong FDRI length")
    tiles = {}
    offset = 0
    for x, r, width, far in layout(chip):
        bram = x is not None and far >> 23
        if bram:
            payload = bytes(data[offset:offset+404*width])
            if payload != bytes(len(payload)):
                tiles["bram", far] = payload
            else:
                offset += len(payload)
                continue
        for m in range(width):
            frame = data[offset:offset + 404]
            offset += 404
            if frame == ZERO:
                continue
            need(x is not None, "nonzero padding")
            words = struct.unpack(">101I", frame)
            h = tiles.get((x, chip["height"] + r), 0)
            # Block RAM contents also change at run time. Their frames carry no ECC.
            code = 0 if bram else ecc(static(words, chip, tiles, x, r, m), mask(chip, tiles, x, r, m, h))
            need(code == words[50] & 8191, f"bad frame ECC at FAR {far + m:08x}")
            if bram:
                continue
            for j, word in enumerate(words):
                if j == 50:
                    word &= ~8191
                    y, bit = chip["height"] + r, m * 32
                else:
                    pos = j - (j > 50)
                    y, bit = r * 50 + pos // 2, m * 64 + pos % 2 * 32
                if word:
                    tiles[x, y] = tiles.get((x, y), 0) | word << bit
    need(offset == len(data), "wrong FDRI length")
    return tiles


def packets(chip, shutdown=False):
    head = [NOP]
    if shutdown:
        head += [0x3003e001, 11, 0x30008001, 18, NOP]
    head += [0x30022001, 0, 0x30020001, 0, 0x30008001, 0, NOP, 0x30008001, 7, NOP, NOP,
             0x30026001, 0, 0x30012001, 0x02003fe5, 0x3001c001, 0, 0x30018001, chip["id"],
             0x30008001, 9, NOP, 0x3000c001, 0x401, 0x3000a001, 0x501, 0x3000c001, 0, 0x30030001, 0]
    head += [NOP] * 8 + [0x30002001, 0, 0x30008001, 1, NOP]
    tail = [NOP, NOP, 0x30008001, 10, NOP, 0x30008001, 3] + [NOP] * 100
    tail += [0x30008001, 5, NOP, 0x30002001, 0x3be0000, 0x3000c001, 0x501, 0x3000a001, 0x501]
    return head, tail


def envelope(chip, data, shutdown=False):
    head, tail = packets(chip, shutdown)
    c = frame_crc(regs_crc(head), data)
    padding = [NOP]*(395 if shutdown else 400)
    return (SYNC + pack(head + [0x30004000, 0x50000000 | word_count(chip)]),
            pack([0x30000001, c] + tail + [0x30000001, regs_crc(tail), NOP, NOP, 0x30008001, 13] + padding))


def encode(tiles, name, part=PART):
    chip = DB["chips"][part.split("-")[0]]
    data = encode_frames(tiles, chip)
    head, tail = envelope(chip, data)
    return b"".join((header(name, len(head)+len(data)+len(tail), part), head, data, tail))


def decode(raw, name=None, part=PART):
    """Only the two observed full-frame packet sequences are legal."""
    chip = DB["chips"][part.split("-")[0]]
    need(len(raw) <= LIMIT, "image exceeds 64 MiB")
    start = read_header(raw, part)
    shutdown = name is None and raw[start+len(SYNC)+4:start+len(SYNC)+8] == pack([0x3003e001])
    if name is not None:
        need(raw[:start] == header(name, len(raw)-start, part), "unexpected header")
    pos = start + len(SYNC) + 4*(len(packets(chip, shutdown)[0])+2)
    end = pos + word_count(chip)*4
    need(end + (519 if shutdown else 524)*4 == len(raw), "wrong image length")
    data = raw[pos:end]
    head, tail = envelope(chip, data, shutdown)
    need(raw[start:pos] == head, "unexpected packet, IDCODE or FAR")
    need(raw[end:] == tail, "bad CRC or startup sequence")
    tiles = decode_frames(data, chip)
    need(data == encode_frames(tiles, chip), "frame readback mismatch")
    return tiles


def decode_openxc7(raw):
    """Read the separate CRC-free xc7frames2bit VC707 reference format only."""
    chip = DB["chips"]["XC7VX485T"]
    start = raw.find(SYNC, 0, 256)
    need(start > 0 and len(raw) <= LIMIT, "invalid OpenXC7 image")
    date = re.search(rb"\d{4}/\d{2}/\d{2}", raw[:start])
    time = re.search(rb"\d{2}:\d{2}:\d{2}", raw[:start])
    need(date and time, "missing OpenXC7 timestamp")
    fields = ("design.frames;Generator=xc7frames2bit", "xc7vx485tffg1761-2",
              date[0].decode("ascii"), time[0].decode("ascii"))
    need(raw[:start] == make_header(fields, len(raw)-start), "unexpected OpenXC7 header")
    head, tail = packets(chip)
    prefix = SYNC + pack(head + [0x30004000, 0x50000000 | word_count(chip)])
    reset = [0x30008001, 7]
    suffix = pack(reset + tail + reset + [NOP, NOP, 0x30008001, 13] + [NOP]*400)
    need(raw.startswith(prefix, start) and raw.endswith(suffix), "unexpected OpenXC7 packets")
    data = raw[start+len(prefix):-len(suffix)]
    tiles = decode_frames(data, chip)
    need(data == encode_frames(tiles, chip), "OpenXC7 frame readback mismatch")
    return tiles

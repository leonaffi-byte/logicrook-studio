# SPDX-License-Identifier: MPL-2.0
"""Virtex-II normal and per-frame debug configuration streams."""
from functools import lru_cache
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_spartan3_decode import checksum_old, part_of
from open_virtex_decode import need, read_header
from open_virtex2_grid import database, geometry, virtex2_grid

COR = 0x43FE5
SYNC = bytes.fromhex("ffffffffaa995566")
NOP = 0x20000000


@lru_cache(None)
def crc_tables():
    # Each input byte's contribution after clocking a word and five address bits.
    return [[checksum_old(0, 0, [i << shift]) for i in range(256)] for shift in range(0, 32, 8)]


def fdri_crc(crc, data):
    a, b, c, d = crc_tables()
    address = checksum_old(0, 2, [0])
    for word, in struct.iter_unpack(">I", data):
        x = word ^ crc
        crc = a[x & 255] ^ b[x >> 8 & 255] ^ c[x >> 16 & 255] ^ d[x >> 24] ^ address
    return crc


def repeats(g):
    # DOUBLE_GRESTORE parts reload minors 1 and 2 of each CLB column.
    if g.double:
        for c in range(1, g.columns - 1):
            if c not in g.ram:
                yield g.start[c] + 1


def write_body(g, frames, debug=False, cor=COR, fixups=()):
    size = g.frame_bits // 8
    out, crc = bytearray(SYNC), 0

    def emit(word):
        out.extend(struct.pack(">I", word))

    def reg(n, value):
        nonlocal crc
        emit(0x30000001 | n << 13)
        emit(value)
        if n != 8:
            crc = 0 if n == 4 and value == 7 else checksum_old(crc, n, [value])

    def data(values, long=False):
        nonlocal crc
        raw = b"".join(f.to_bytes(size, "big") for f in values)
        emit(0x30004000 if long else 0x30004000 | len(raw) // 4)
        if long:
            emit(0x50000000 | len(raw) // 4)
        out.extend(raw)
        emit(fdri_crc(crc, raw))
        crc = 0

    if debug:
        reg(8, 0)
    reg(4, 7)
    reg(11, size // 4 - 1)
    reg(9, cor)
    reg(14, int(g.db["devices"][g.device]["data"]["IDCODE"], 2))
    reg(6, 0)
    reg(4, 9)
    reg(1, 0)
    reg(4, 1)
    if debug:
        for far, frame in zip(g.far, frames, strict=True):
            data([frame])
            reg(8, far)
        data([0])
    else:
        data([*frames, 0], True)
    reg(4, 10)
    reg(4, 3)
    for _ in range(size // 4):
        emit(NOP)
    if g.double:
        reg(4, 1)
        for i in repeats(g):
            reg(1, g.far[i])
            data([frames[i], frames[i + 1], 0])
        for address, value in fixups:
            reg(1, address)
            data([value, 0])
        reg(4, 10)
    reg(4, 5)
    reg(5, 0)
    reg(0, crc)
    reg(4, 13)
    for _ in range(4):
        emit(NOP)
    return bytes(out)


def load(raw, db=None, full=True):
    """Validate complete packet sequence, lengths, addresses, CRCs and repeated frames."""
    try:
        fields, body = read_header(raw)
    except IndexError as exc:
        raise ValueError("truncated header") from exc
    need(list(fields) == list("abcd"), "incomplete header")
    db = db or database()
    device, _ = part_of(fields["b"], db)
    g = (virtex2_grid if full else geometry)(device, db)
    size = g.frame_bits // 8
    need(body.startswith(SYNC), "missing synchronisation word")
    pos, crc = len(SYNC), 0

    def word():
        nonlocal pos
        need(pos + 4 <= len(body), "truncated packet")
        v = int.from_bytes(body[pos:pos + 4], "big")
        pos += 4
        return v

    def check(expected):
        value = word()
        need(expected == value, f"offset {pos - 4}: expected {expected:08x}, got {value:08x}")

    def reg(n, expect=None):
        nonlocal crc
        check(0x30000001 + n * 8192)
        v = word()
        need(expect is None or v == expect, f"register {n}: unexpected value {v:08x}")
        if n != 8:
            crc = 0 if n == 4 and v == 7 else checksum_old(crc, n, [v])
        return v

    def block(count):
        nonlocal pos, crc
        header = word()
        if header == 0x30004000:
            check(0x50000000 + count * size // 4)
        else:
            need(header == 0x30004000 + count * size // 4, "wrong frame count")
        end = pos + count * size
        need(end <= len(body), "truncated FDRI")
        data = memoryview(body)[pos:end]
        pos = end
        check(fdri_crc(crc, data))
        crc = 0
        return [int.from_bytes(data[k:k + size], "big") for k in range(0, len(data), size)]

    debug = body[pos:pos + 4] == bytes.fromhex("30010001")
    if debug:
        reg(8, 0)
    reg(4, 7)
    reg(11, size // 4 - 1)
    cor = reg(9)
    reg(14, int(db["devices"][device]["data"]["IDCODE"], 2))
    reg(6, 0)
    reg(4, 9)
    reg(1, 0)
    reg(4, 1)
    if debug:
        frames = []
        for address in g.far:
            frames.extend(block(1))
            reg(8, address)
        pad, = block(1)
    else:
        frames = block(g.frames + 1)
        pad = frames.pop()
    need(not pad, "nonempty padding frame")
    reg(4, 10)
    reg(4, 3)
    for _ in range(size // 4):
        check(NOP)
    g.fixups = []
    if g.double:
        reg(4, 1)
        for i in repeats(g):
            reg(1, g.far[i])
            need(block(3) == frames[i:i + 2] + [0], "unsupported configuration fixup")
        # Additional single-frame rewrites occur in vendor DCI designs.
        # Preserve them for analysis only. The driver refuses these.
        while body[pos:pos + 4] == bytes.fromhex("30002001"):
            address = reg(1)
            need(address in g.far, "unknown fixup address")
            value, pad = block(2)
            need(not pad, "nonempty fixup pad")
            g.fixups.append((address, value))
        reg(4, 10)
    reg(4, 5)
    reg(5, 0)
    reg(0, crc)
    reg(4, 13)
    for _ in range(4):
        check(NOP)
    need(pos == len(body), "trailing configuration bytes")
    return g, frames, fields, debug, cor


def rebuild(decoded):
    g, frames, fields, debug, cor = decoded
    header = bytearray.fromhex("00090ff00ff00ff00ff0000001")
    for key in "abcd":
        value = fields[key].encode() + b"\0"
        header.extend(key.encode() + len(value).to_bytes(2, "big") + value)
    body = write_body(g, frames, debug, cor, g.fixups)
    return header + b"e" + len(body).to_bytes(4, "big") + body

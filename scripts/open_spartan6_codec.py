# SPDX-License-Identifier: MPL-2.0
"""Spartan-6 packets, checksums, frame order and sparse tile contents.

See Project Combine public/spartan6/src/{chip,expand}.rs and xilinx-bitstream/src/{parse,packet}.rs.
A tile is an integer with 64 bits per frame. Keys of the tile dictionary:
(x, y) cells, ("H", x, region) and ("S", y) and ("T", region) clock rows and center spine,
("B", x, y) block RAM contents, ("I", x, y) pads, ("K", side) edge clock settings.
"""
import gzip
import json
from pathlib import Path
import struct

LIMIT = 8 * 1024 * 1024
DB = json.loads(gzip.decompress((Path(__file__).resolve().parents[1] / "lib/open_spartan6.json.gz").read_bytes()))
WIDTH = dict(io=30, clexl=30, clexm=31, clexl_clk=31, bram=25, dsp=24, dsp_gt=31)
SPINE = 4
FRAME = 130
RAM = 18 * FRAME
HEADER = bytes.fromhex("00090ff00ff00ff00ff0000001")
SYNC = b"\xff" * 16 + bytes.fromhex("aa995566")
NOP = b"\x20\x00"
CRC, FAR_MAJ, FDRI, CMD, FLR, IDCODE = 0, 1, 3, 5, 13, 14
M64 = (1 << 64) - 1
ZERO = bytes(FRAME)
PADDING = b"\xff" * (2*FRAME)
RUN = 64
ZEROS = bytes(FRAME * RUN)


def need(condition, message):
    if not condition:
        raise ValueError(message)


class Chip:
    """Geometry of one model: frame positions, pads and the cells without routing or logic."""
    def __init__(self, model):
        entry = DB["models"][model]
        data = DB["chips"][entry["chip"]]
        self.model, self.id, self.off = model, entry["id"], frozenset(entry["off"])
        self.cols = [c[0] for c in data["cols"]]
        self.width, self.height, self.clk = len(self.cols), len(data["rows"]), data["clk"]
        self.mid, self.regions = self.height//2, self.height//16
        self.dcm, self.pll = data["dcm"], data["pll"]
        self.east, self.west = ([(x, range(a, b)) for x, a, b in data[k]] for k in ("east", "west"))
        self.holes, self.taken = ({(x, y) for a, b, c, d in data[k] for x in range(a, b) for y in range(c, d)}
                                  for k in ("ints", "sites"))
        # Main frames: four of the spine, every column, then two filled with ones, per region from the bottom.
        self.start, offset = [], SPINE
        for kind in self.cols:
            self.start.append(offset)
            offset += WIDTH[kind]
        self.stride = offset + 2
        self.ram = [x for x, kind in enumerate(self.cols) if kind == "bram"]
        self.main = self.stride * self.regions
        # Pads and the four edge clock settings, counterclockwise from the bottom of the east side.
        self.io, self.pads, size = {}, set(), 0
        rows, top = data["rows"], self.height

        def add(key, length=128):
            nonlocal size
            self.io[key] = size
            size += length

        def edge(x, low, words):
            for y, word in ((low, "o"), (low + (1 if low == 0 else -1), "i")):
                if words:
                    self.pads.add((x, y))
            return [("I", x, y) for y, word in ((low + (1 if low == 0 else -1), "i"), (low, "o")) if word in words]

        for y in range(top):
            if y == self.mid:
                add(("K", "E"), 384)
            if "e" in rows[y]:
                add(("I", self.width-1, y))
                self.pads.add((self.width-1, y))
        for x in reversed(range(self.width)):
            if x == self.clk:
                add(("K", "N"), 384)
            for key in edge(x, top-1, data["cols"][x][2]):
                add(key)
        for y in reversed(range(top)):
            if "w" in rows[y]:
                add(("I", 0, y))
                self.pads.add((0, y))
            if y == self.mid:
                add(("K", "W"), 384)
        for x in range(self.width):
            for key in edge(x, 0, data["cols"][x][1]):
                add(key)
            if x == self.clk:
                add(("K", "S"), 384)
        self.io_bits = size
        # Cells whose routing uses the pad encoding: all pad cells and some clock manager rows.
        self.coded = self.pads | {(self.clk, y+d) for y in self.dcm for d in (-1, 0)}
        self.coded |= {(self.clk, y) for y in self.pll}
        self.words = 65 * (self.main + 4*18*len(self.ram)*self.regions) + size//16 + 1

    def logic(self, x, y):
        """Cell class of a usable logic block."""
        kind = self.cols[x]
        if kind.startswith("cle") and x not in self.off and (x, y) not in self.taken and 0 <= y < self.height:
            return "CLEXM" if kind == "clexm" else "CLEXL"
        return None

    def blank(self):
        """Settings of an image without a design. All published images agree on them."""
        row, bit = DB["blank"]["dcm"]
        result = {("S", y+row): 1 << bit for y in self.dcm}
        result[0, 0] = sum(1 << b for b in DB["blank"]["sw"])
        result[self.width-1, 0] = sum(1 << b for b in DB["blank"]["se"])
        return result


def sources(part):
    """Pad cell and index of every bonded user pin."""
    chip = DB["chips"][DB["models"][part.split("-")[0]]["chip"]]
    width, height = len(chip["cols"]), len(chip["rows"])
    place = dict(W=lambda p, i: [0, p, i], E=lambda p, i: [width-1, p, i],
                 S=lambda p, i: [p, 1 - i//2, i % 2], N=lambda p, i: [p, height - 2 + i//2, i % 2])
    return {pin: place[side](pos, i) for pin, (side, pos, i) in DB["bonds"][DB["packages"][part]].items()}


def crc(c, reg, data):
    """22-bit register, shifted once per 16-bit word."""
    add = reg << 16
    for w in struct.unpack(f">{len(data)//2}H", data):
        c = (c << 1) ^ add ^ w
        if c & 0x400000:
            c ^= 0x409081
    return c


def jump(size):
    """Effect of a run of zero words on FDRI. It is affine, so tabulate it per byte."""
    zero = bytes(size)
    base = crc(0, FDRI, zero)
    unit = [crc(1 << i, FDRI, zero) ^ base for i in range(22)]
    tables = []
    for low in (0, 8, 16):
        table = [0]
        for i in range(low, min(low+8, 22)):
            table += [t ^ unit[i] for t in table]
        tables.append(table)
    a, b, c = tables
    return lambda x: base ^ a[x & 255] ^ b[x >> 8 & 255] ^ c[x >> 16]


jump_frame, jump_run = jump(FRAME), jump(FRAME * RUN)


def frames_crc(c, data):
    data = bytes(data)
    for start in range(0, len(data), len(ZEROS)):
        chunk = data[start:start+len(ZEROS)]
        if chunk == ZEROS:
            c = jump_run(c)
            continue
        for i in range(0, len(chunk), FRAME):
            frame = chunk[i:i+FRAME]
            c = jump_frame(c) if frame == ZERO else crc(c, FDRI, frame)
    return c


def shift(row):
    """Position of a cell row in its frame. The clock row sits between the eighth and ninth cell."""
    return 64*row + (16 if row >= 8 else 0)


def encode_frames(tiles, chip):
    main, ram, pads = {}, {}, 0
    data = bytearray(2 * chip.words)
    after = FRAME * chip.main
    for key, value in tiles.items():
        if not value:
            continue
        kind = key[0]
        if kind == "B":
            x, y = key[1:]
            start = after + RAM * (4*len(chip.ram)*(y//16) + 4*chip.ram.index(x) + y % 16//4)
            need(len(value) == RAM, "block RAM size")
            data[start:start+RAM] = value
            continue
        if kind in ("I", "K"):
            need(value >> (128 if kind == "I" else 384) == 0, "bit outside pad settings")
            pads |= value << chip.io[key]
            continue
        size = 64
        if kind == "S":
            region, low, base, width = key[1]//16, shift(key[1] % 16), 0, SPINE
        elif kind in ("H", "T"):
            region, low, size = key[-1], 512, 16
            base, width = (0, SPINE) if kind == "T" else (chip.start[key[1]], WIDTH[chip.cols[key[1]]])
        else:
            region, low = key[1]//16, shift(key[1] % 16)
            base, width = chip.start[kind], WIDTH[chip.cols[kind]]
        need(value >> size*width == 0, f"bit outside the frames of {key}")
        frame, mask = region*chip.stride + base, (1 << size) - 1
        while value:
            step = ((value & -value).bit_length() - 1)//size
            value >>= size*step
            frame += step
            main[frame] = main.get(frame, 0) | (value & mask) << low
            value >>= size
            frame += 1
    for frame, value in main.items():
        data[FRAME*frame:FRAME*(frame+1)] = value.to_bytes(FRAME, "big")
    for region in range(chip.regions):
        end = FRAME*chip.stride*(region+1)
        data[end-len(PADDING):end] = PADDING
    size = chip.io_bits//8
    data[-2-size:-2] = pads.to_bytes(size, "big")
    return data


def decode_frames(data, chip):
    need(len(data) == 2*chip.words, "wrong frame data length")
    data = bytes(data)
    tiles = {}
    for region in range(chip.regions):
        first = region*chip.stride
        end = FRAME*(first+chip.stride)
        need(data[end-len(PADDING):end] == PADDING, "unexpected padding frames")
        for x in range(-1, chip.width):
            base, width = (0, SPINE) if x < 0 else (chip.start[x], WIDTH[chip.cols[x]])
            for minor in range(width):
                offset = FRAME*(first+base+minor)
                frame = data[offset:offset+FRAME]
                if frame == ZERO:
                    continue
                value = int.from_bytes(frame, "big")
                for row in range(17):
                    # Row 8 of the frame is the 16-bit clock row.
                    if row == 8:
                        part, value = value & 0xffff, value >> 16
                        key, low = ("T", region) if x < 0 else ("H", x, region), 16*minor
                    else:
                        part, value = value & M64, value >> 64
                        y = 16*region + row - (row > 8)
                        key, low = ("S", y) if x < 0 else (x, y), 64*minor
                    if part:
                        tiles[key] = tiles.get(key, 0) | part << low
    offset = FRAME*chip.main
    empty = bytes(RAM)
    for region in range(chip.regions):
        for x in chip.ram:
            for y in range(16*region, 16*region+16, 4):
                block = data[offset:offset+RAM]
                offset += RAM
                if block != empty:
                    tiles["B", x, y] = block
    pads = int.from_bytes(data[offset:-2], "big")
    need(data[-2:] == b"\0\0", "data in the last word")
    if pads:
        for key, low in chip.io.items():
            if part := pads >> low & (1 << (128 if key[0] == "I" else 384)) - 1:
                tiles[key] = part
    return tiles


def packets(chip, data):
    """The register sequence of an uncompressed image, as (register, payload). None stands for a pause."""
    def reg(number, value, size=1):
        return number, value.to_bytes(2*size, "big")

    flr = chip.io_bits//16
    return [reg(CMD, 7), None, reg(FLR, flr), reg(10, 0x3d00), reg(11, 0x09ee), reg(IDCODE, chip.id, 2),
            reg(7, 0xcf), reg(6, 0x81), *[None]*17, reg(28, 0x3cc8), reg(12, 0x0881), reg(33, 0), reg(16, 0x1f),
            reg(15, 0xffff), reg(25, 5), reg(26, 4), reg(24, 0x100), *[reg(n, 0) for n in range(19, 24)],
            reg(29, 0x1be2), reg(30, 0, 2), None, None, reg(FAR_MAJ, 0, 2), reg(CMD, 1), (FDRI, data),
            *[None]*24, reg(CMD, 10), reg(CMD, 3), *[None]*4, reg(CMD, 10), reg(CMD, 5), reg(7, 0xff), reg(6, 0x81),
            (CRC, b""), reg(CMD, 13), *[None]*14]


def write_packets(items):
    out = bytearray(SYNC)
    c = 0
    for item in items:
        if item is None:
            out += NOP
            continue
        reg, data = item
        n = len(data)//2
        if reg == CRC:
            out += struct.pack(">HI", 0x3002, c)
            continue
        if n < 32:
            out += struct.pack(">H", 0x3000 | reg << 5 | n) + data
            c = 0 if (reg, data) == (CMD, b"\0\7") else crc(c, reg, data)
        else:
            c = frames_crc(c, data) if reg == FDRI else crc(c, reg, data)
            out += struct.pack(">HI", 0x5000 | reg << 5, n) + data + struct.pack(">I", c)
    return out


def read_packets(raw, start):
    """Split a stream into its registers. Both checksums have to match."""
    need(raw[start:start+len(SYNC)] == SYNC, "bad sync")
    pos, c, checks, items = start+len(SYNC), 0, 0, []

    def take(size):
        nonlocal pos
        need(pos+size <= len(raw), "truncated packet")
        pos += size
        return raw[pos-size:pos]

    while pos < len(raw):
        head = take(2)
        if head == NOP:
            items.append(None)
            continue
        word = int.from_bytes(head, "big")
        reg, n, wide = word >> 5 & 63, word & 31, word >> 11 == 10
        need(word >> 11 == 6 or wide and not n, "invalid packet")
        if wide:
            n = int.from_bytes(take(4), "big")
            need(reg == FDRI and n > 31, "invalid long packet")
        data = take(2*n)
        if reg == CRC:
            need(n == 2 and int.from_bytes(data, "big") == c, "bad checksum")
            checks += 1
            items.append((CRC, b""))
            continue
        c = 0 if (reg, data) == (CMD, b"\0\7") else frames_crc(c, data) if wide else crc(c, reg, data)
        if wide:
            need(int.from_bytes(take(4), "big") == c, "bad frame checksum")
            checks += 1
        items.append((reg, data))
    need(checks >= 2, "missing checksum")
    return items


def make_header(fields, size):
    raw = HEADER
    for k, v in zip(b"abcd", fields):
        need(len(v) < 65535, "oversized header field")
        raw += struct.pack(">BH", k, len(v) + 1) + v.encode("ascii") + b"\0"
    return raw + b"e" + struct.pack(">I", size)


def part_field(part):
    return part[2:].lower().replace("-", "")


def read_header(raw, part=None):
    need(raw.startswith(HEADER), "bad bit header")
    i, fields = len(HEADER), []
    for tag in b"abcd":
        need(i + 3 <= len(raw) and raw[i] == tag, "missing header field")
        n = int.from_bytes(raw[i+1:i+3], "big")
        i += 3
        need(n > 1 and i+n <= len(raw) and raw[i+n-1] == 0, "invalid header string")
        fields.append(raw[i:i+n-1].decode("ascii"))
        i += n
    i += 5
    need(i < len(raw), "missing payload")
    need(part is None or fields[1] == part_field(part), "wrong device or package")
    need(raw[:i] == make_header(fields, len(raw)-i), "incorrect payload length")
    return fields, i


def header(name, size, part):
    return make_header((name + ";UserID=0xFFFFFFFF", part_field(part), "2000/01/01", "00:00:00"), size)


def encode(tiles, name, part, chip=None):
    chip = chip or Chip(part.split("-")[0])
    payload = write_packets(packets(chip, encode_frames(tiles, chip)))
    return header(name, len(payload), part) + bytes(payload)


def decode(raw, name, part, chip=None):
    """Read back an image of this tool. Every byte has to be accounted for."""
    chip = chip or Chip(part.split("-")[0])
    need(len(raw) <= LIMIT, "image exceeds 8 MiB")
    _, start = read_header(raw, part)
    need(raw[:start] == header(name, len(raw)-start, part), "unexpected header")
    items = read_packets(raw, start)
    data = [item[1] for item in items if item and item[0] == FDRI]
    need(len(data) == 1, "expected one block of frames")
    need(items == packets(chip, data[0]), "unexpected register sequence")
    tiles = decode_frames(data[0], chip)
    need(encode_frames(tiles, chip) == data[0], "frame encoding")
    return tiles

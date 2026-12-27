#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""MAX V and MAX II image tables, POF container and fuse decoder.

  open_maxv_image.py IMAGE.pof [--verilog FILE]

The decoder knows nothing about the fitter. It starts from the POF bytes and
rebuilds the circuit as Verilog, with one port per pin. It stops at any fuse
or feature it cannot explain.
"""
import argparse
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
FUSES = {"240z": 53248, "570z": 110592, "1270z": 208896, "2210z": 348160}
MAX_POF_BYTES = 2 * 1024 * 1024
MAX_POF_PACKETS = 1024
MAX_MUX_DEPTH = 64
# LUT input muxes: position is 3 * mux6 + mux3. L is a local line, the output
# of a cell in the same LAB. LAB control lines 0, 2, 4 use c and 1, 3, 5 use d.
PORTS = {
    "a": "0 3 8 1 6 15 9 11 14 18 22 25 19 L3 L8 L4 L5 L6".split(),
    "b": "2 7 17 4 5 10 12 13 16 20 23 24 21 L0 L7 L1 L2 L9".split(),
    "c": "0 3 8 2 7 17 9 11 14 18 22 25 21 L0 L7 L4 L5 L6".split(),
    "d": "1 6 15 4 5 10 12 13 16 20 23 24 19 L3 L8 L1 L2 L9".split(),
}
# Pads at the top and bottom have a smaller output mux: 3 * mux4 + mux3.
COLUMN = [None, 0, 1, 2, 3, 4, None, 5, 6, 7, 8, 9]


# Buffer in the next LAB behind each pad's fast output.
FAST = {"left": (4, 6, 8, 18, 16, 14, 12), "right": (5, 7, 9, 19, 17, 15),
        "top": (7, 5, 3, 1), "bottom": (11, 13, 15, 17)}


class ImageError(ValueError):
    pass


def rows(name):
    text = (ROOT / "lib" / name).read_text(encoding="utf-8")
    return [line.split("\t") for line in text.splitlines()
            if line and line[0] != "#"]


def packages():
    head, *body = rows("open_maxv_pins.tsv")
    return {row[0]: {"die": row[1], "clocks": row[2].split(","),
                     "pins": dict(item.split("=") for item in row[3].split())}
            for row in body}


def package(part):
    """Package table for a part code such as 5M240ZT100C5."""
    match = re.fullmatch(r"((?:5M\d+Z|EPM\d+)[A-Z]\d+)[A-Z]\d", part)
    found = match and packages().get(match[1])
    if not found:
        raise ImageError(f"Unsupported device: {part}")
    return found


class Die:
    def __init__(self, name):
        self.name, self.size = name, FUSES[name]
        self.fuse, self.muxes, keys, shapes = {}, {}, {}, {}
        for row in rows(f"open_maxv_{name}.tsv"):
            if row[0] == "base":
                self.base = {int(item) for item in row[1].split()}
            elif row[0] == "keys":
                keys[row[1]] = row[2].split()
            elif row[0] == "shape":
                shapes[row[1]] = row[2].split()
            elif row[0] == "block":
                kind = row[1].split()[0]
                self.fuse[row[1]] = {
                    key: int(row[3]) + int(at)
                    for key, at in zip(keys[kind], shapes[row[2]]) if at != "-"}
            elif row[0] == "mux":
                self.muxes[row[1], int(row[2])] = dict(
                    item.split(">") for item in row[3].split())
        self.at = {fuse: (block, key) for block, fuses in self.fuse.items()
                   for key, fuse in fuses.items()}

    def marker(self, fuse):
        """Two bits in every word are always 0."""
        word, second = (64, 33) if self.size <= 110592 else (128, 65)
        return fuse % word in (0, second)


def checksum(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x8408 if crc & 1 else 0)
    return crc ^ 0xFFFF


def write_pof(die, part, zeros):
    data = bytearray(b"\xff" * (die.size // 8))
    for fuse in range(die.size):
        if fuse in zeros or die.marker(fuse):
            data[fuse >> 3] &= ~(1 << (fuse & 7))
    packets = [(1, b"LogicRook open MAX V fitter\0"),
               (2, part.encode() + b"\0"), (3, b"Untitled\0"), (5, b"\0\0"),
               (17, struct.pack("<IHIH", 0, 0, die.size, 1) + data),
               (24, struct.pack("<IHIH", 0, 0, 8192, 1) + b"\xff" * 1024)]
    out = bytearray(b"POF\0" + struct.pack("<II", 0x10000, len(packets) + 1))
    for tag, body in packets:
        out += struct.pack("<HI", tag, len(body)) + body
    out += struct.pack("<HI", 8, 2)
    return bytes(out + struct.pack("<H", checksum(out)))


def read_pof(image):
    """Return the part code and the set of fuses stored as 0."""
    if len(image) < 14 or len(image) > MAX_POF_BYTES or image[:4] != b"POF\0":
        raise ImageError("Not a POF file")
    if checksum(image[:-2]) != struct.unpack("<H", image[-2:])[0]:
        raise ImageError("Bad POF checksum")
    count, at, packets = struct.unpack_from("<I", image, 8)[0], 12, {}
    if count == 0 or count > MAX_POF_PACKETS:
        raise ImageError("Bad POF packet count")
    for _ in range(count):
        if at + 6 > len(image):
            raise ImageError("Truncated POF packet header")
        tag, size = struct.unpack_from("<HI", image, at)
        if size > len(image) - (at + 6):
            raise ImageError("Truncated POF packet payload")
        packets[tag] = image[at + 6:at + 6 + size]
        at += 6 + size
    if at != len(image) or not {2, 17} <= packets.keys():
        raise ImageError("Bad POF packets")
    try:
        part = packets[2].rstrip(b"\0").decode("ascii")
    except UnicodeDecodeError as exc:
        raise ImageError("Invalid POF part name") from exc
    if len(packets[17]) < 12:
        raise ImageError("Truncated POF fuse packet")
    size, data = FUSES[package(part)["die"]], packets[17][12:]
    if packets[17][:12] != struct.pack("<IHIH", 0, 0, size, 1) \
            or len(data) * 8 != size:
        raise ImageError("Wrong fuse count for the part")
    return part, {fuse for fuse in range(size)
                  if not data[fuse >> 3] >> (fuse & 7) & 1}


MUX = """function automatic lr_lut(input [15:0] t, input [3:0] i);
  reg [7:0] u; reg [3:0] v; reg [1:0] w;
  begin
    u = i[3] ? t[15:8] : t[7:0]; v = i[2] ? u[7:4] : u[3:0];
    w = i[1] ? v[3:2] : v[1:0]; lr_lut = i[0] ? w[1] : w[0];
  end
endfunction"""


class Decoder:
    def __init__(self, die, table, zeros):
        self.die = die
        self.pin = {place: name for name, place in table["pins"].items()}
        self.clocks = table["clocks"]
        self.active = {}
        for fuse in range(die.size):
            if die.marker(fuse):
                if fuse not in zeros:
                    raise ImageError(f"Marker fuse {fuse} is not 0")
            elif fuse in die.at:
                if fuse in zeros:
                    block, key = die.at[fuse]
                    self.active.setdefault(block, set()).add(key)
            elif (fuse in zeros) != (fuse in die.base):
                raise ImageError(f"Unknown fuse {fuse}")
        self.cells, self.order = {}, []
        self.luts, self.regs, self.used = [], [], set()

    def has(self, block, key):
        return key in self.active.get(block, ())

    def choice(self, block, prefix, sizes):
        """Position in a two-stage mux, or None when it is off."""
        picks = []
        for size in sizes:
            found = [key for key in self.active.get(block, ())
                     if key.startswith(f"{prefix}{size}.")]
            if len(found) > 1:
                raise ImageError(f"{block} {prefix} has two inputs selected")
            picks.append(found[0].rsplit(".", 1)[1] if found else None)
        if picks == [None, None]:
            return None
        if None in picks:
            raise ImageError(f"{block} {prefix} is half selected")
        return picks[0] + picks[1]

    def wire(self, node, seen=()):
        """Name the net on a routing node."""
        kind, place = node[0], node[1:]
        if kind == "p":
            block = "ioc " + place
            if self.has(block, "input_off") or place not in self.pin:
                raise ImageError(f"{block} is read but is not an input")
            self.used.add(place)
            return "pin" + self.pin[place]
        if kind == "g":
            return self.clock(int(place), None)
        if kind in "bl":
            x, y, n = place.split(".")
            side = "local" if kind == "l" else ("left", "right")[int(n) % 2]
            cell = f"{x}.{y}.{n if kind == 'l' else int(n) // 2}"
            lut = self.has("lc " + cell, f"output_{side}.lut")
            return self.cell(cell, "c" if lut else "r")
        x, y, index = place.split(".")
        return self.mux(f"{kind}4 {x}.{y}", int(index), seen)

    def mux(self, block, index, seen=()):
        key = (block, index)
        if key in seen:
            raise ImageError(f"Routing cycle at {block} mux {index}")
        if len(seen) >= MAX_MUX_DEPTH:
            raise ImageError(f"Routing depth limit exceeded at {block} mux {index}")
        prefix = f"i{index}."
        single = [k for k in self.active.get(block, ())
                  if k.startswith(prefix) and len(k) > len(prefix) and k[len(prefix)] in "di"]
        pick = self.choice(block, prefix, "43")
        if len(single) + (pick is not None) != 1:
            raise ImageError(f"{block} mux {index} has "
                             f"{len(single) + (pick is not None)} inputs")
        name = single[0][len(prefix):] if single else pick
        start = self.die.muxes.get((block, index), {}).get(name)
        if start is None:
            raise ImageError(f"{block} mux {index} input {name} is unknown")
        return self.wire(start, (*seen, key))

    def clock(self, index, column):
        block = f"global {index}"
        if self.has(block, "internal"):
            raise ImageError("An internal global signal is not supported")
        if self.has(block, "row.off") or column and self.has(
                block, f"column{column}.off"):
            raise ImageError(f"{block} is used but switched off")
        return self.wire("p" + self.place(self.clocks[index]))

    def place(self, pin):
        found = next((place for place, name in self.pin.items() if name == pin), None)
        if found is None:
            raise ImageError(f"Unknown pin {pin}")
        return found

    def local(self, x, y, block, prefix, port):
        """Net on a LUT input or a LAB control line."""
        pick = self.choice(block, prefix, "63")
        if pick is None:
            return None
        line = PORTS[port][3 * int(pick[0]) + int(pick[1])]
        if line[0] == "L":
            return self.wire(f"l{x}.{y}.{line[1:]}")
        return self.mux(f"lab {x}.{y}", int(line))

    def control(self, x, y, index):
        net = self.local(x, y, f"lab {x}.{y}", f"k{index}.", "cd"[index % 2])
        if net is None:
            raise ImageError(f"lab {x}.{y} control {index} has no input")
        return net

    def cell(self, place, kind):
        if (place, kind) not in self.cells:
            self.cells[place, kind] = None
            self.order.append((place, kind))
        return f"{kind}_{place.replace('.', '_')}"

    def lut(self, place, split=False):
        x, y, n = place.split(".")
        block = "lc " + place
        if block not in self.die.fuse:
            raise ImageError(f"Unknown logic cell {place}")
        table = sum(1 << i for i in range(16) if not self.has(block, f"lut.{i}"))
        nets = [self.local(x, y, block, port, port) for port in "abcd"]
        if self.has(block, "carry_in"):
            if nets[2]:
                raise ImageError(f"{block} has two inputs on port c")
            nets[2] = self.carry_net(place)
        if self.arithmetic(place):
            # The upper half of the LUT is the sum, the lower half the carry.
            if nets[3]:
                raise ImageError(f"{block} uses port d and a carry output")
            table = table >> 8 | table >> 8 << 8
        if self.has(block, "feedback"):
            nets[2] = "~" + self.cell(place, "r")
        if not self.has(block, "lut_chain.off"):
            if n == "0":
                raise ImageError(f"{block} has no preceding LUT in its LAB")
            nets[3] = "~" + self.cell(f"{x}.{y}.{int(n) - 1}", "c")
        for at, net in enumerate(nets):
            if net is None and any((table >> i ^ table >> (i | 1 << at)) & 1
                                   for i in range(16) if not i >> at & 1):
                raise ImageError(f"{block} reads an open input")
        name = "d" * split + self.cell(place, "c")
        return (f"assign {name} = 16'h{table:04x} >> "
                "{" + ", ".join(net or "1'b1" for net in reversed(nets)) + "};")

    def arithmetic(self, place):
        """A cell is in arithmetic mode when the next one takes its carry."""
        x, y, n = map(int, place.split("."))
        after = f"{x}.{y}.{n + 1}" if n < 9 else f"{x + 1}.{y}.0"
        return self.has("lc " + after, "carry_in")

    def carry_net(self, place):
        """Carry input as the sum half sees it. The carry half sees ~this."""
        x, y, n = map(int, place.split("."))
        before = f"{x}.{y}.{n - 1}" if n else f"{x - 1}.{y}.9"
        if "lc " + before not in self.die.fuse:
            raise ImageError(f"lc {place} has no cell to take a carry from")
        return ("" if n in (0, 5) else "~") + self.cell(before, "k")

    def carry(self, place, split=False):
        x, y, _ = place.split(".")
        block = "lc " + place
        table = sum(1 << i for i in range(8) if not self.has(block, f"lut.{i}"))
        nets = [self.local(x, y, block, port, port) for port in "ab"] + [None]
        if self.has(block, "carry_in"):
            nets[2] = "~" + self.carry_net(place)
        for at, net in enumerate(nets):
            if net is None and any((table >> i ^ table >> (i | 1 << at)) & 1
                                   for i in range(8) if not i >> at & 1):
                raise ImageError(f"{block} carry reads an open input")
        nets = [(net or "1'b1").replace("~~", "") for net in reversed(nets)]
        name = "d" * split + self.cell(place, "k")
        return f"assign {name} = 8'h{table:02x} >> {{{', '.join(nets)}}};"

    def register(self, place, split=False):
        x, y, n = place.split(".")
        block, lab = "lc " + place, f"lab {x}.{y}"
        chain = not self.has(block, "register_chain.off")
        if chain and n == "0":
            raise ImageError(f"{block} has no preceding register in its LAB")
        if self.has(block, "s_clr_load"):
            raise ImageError(f"{block} uses synchronous load or clear")
        if self.has(lab, "a_load.control"):
            raise ImageError(f"{lab} uses asynchronous load")
        which = 2 if self.has(block, "clk2") else 1
        picks = [key for key in self.active.get(lab, ())
                 if re.match(rf"clk{which}\.(global|control$)", key)]
        if len(picks) != 1:
            raise ImageError(f"{lab} clk{which} has {len(picks)} inputs")
        if picks[0].endswith("control"):
            select = self.has(lab, "clk1.control_0_not_1" if which == 1
                              else "clk2_a_load.control_3_not_2")
            clock = self.control(x, y, ((1, 0), (2, 3))[which - 1][select])
        else:
            clock = self.clock(int(picks[0][-1]), x)
        edge = "negedge" if self.has(lab, f"clk{which}.invert") else "posedge"
        name = self.cell(place, "r")
        clear = "a_clr1" if self.has(block, "a_clr1") else "a_clr2"
        events, body = f"{edge} {clock}", ""
        clock = ("~" if edge == "negedge" else "") + clock
        reset, enable = "1'b0", "1'b1"
        if not self.has(lab, clear + ".off"):
            low = not self.has(lab, clear + ".invert")
            if self.has(lab, clear + ".global"):
                picks = [key for key in self.active[lab]
                         if key.startswith("a_clr.global")]
                if len(picks) != 1:
                    raise ImageError(f"{lab} {clear} has no single input")
                net = self.clock(int(picks[0][-1]), x)
            else:
                net = self.control(
                    x, y, 5 if self.has(lab, clear + ".control_5_not_4") else 4)
            events += f" or {'negedge' if low else 'posedge'} {net}"
            reset = ("~" if low else "") + net
            body = f"if ({reset}) {name} <= 0; else "
        if not self.has(lab, f"ena{which}.off"):
            if which == 1:
                select = self.has(lab, "ena1.control_3_not_2")
                net = self.control(x, y, (2, 3)[select])
                low = self.has(lab, "ena1.invert")
            else:
                select = self.has(lab, "ena2_s_load.control_0_not_1")
                net = self.control(x, y, (1, 0)[select])
                low = self.has(lab, "ena2_s_load.invert")
            enable = ("~" if low else "") + net
            body += f"if ({enable}) "
        data = (self.cell(f"{x}.{y}.{int(n) - 1}", "r") if chain
                else self.cell(place, "c"))
        if split:
            return (f"assign d{name} = {enable} ? {data} : {name}, "
                    f"clk{name} = {clock}, clr{name} = {reset};")
        return f"always @({events}) {body}{name} <= {data};"

    def pad(self, place, what):
        """Net and inversion on a pad's output or enable. None is constant 1."""
        block = "ioc " + place
        x, y = place.split(".")[:2]
        side = "output6.0" in self.die.fuse[block]
        pick = self.choice(block, what, "63" if side else "43")
        line = None
        if pick is not None:
            line = 3 * int(pick[0]) + int(pick[1])
            line = line if side else COLUMN[line]
        invert = self.has(block, what + "_invert")
        if line is None:
            if pick not in (None, "20"):
                raise ImageError(f"{block} {what} input {pick} is unknown")
            return None, invert
        return self.mux(f"iob {x}.{y}", line), invert

    def fast(self, place):
        x, y, n = map(int, place.split("."))
        if f"lab {x + 1}.{y}" in self.die.fuse:
            side, x = "left", x + 1
        elif f"lab {x - 1}.{y}" in self.die.fuse:
            side, x = "right", x - 1
        elif f"lab {x}.{y - 1}" in self.die.fuse:
            side, y = "top", y - 1
        elif f"lab {x}.{y + 1}" in self.die.fuse:
            side, y = "bottom", y + 1
        else:
            raise ImageError(f"ioc {place} has no adjacent LAB for fast output")
        if not 0 <= n < len(FAST[side]):
            raise ImageError(f"ioc {place} fast output is not supported")
        return self.wire(f"b{x}.{y}.{FAST[side][n]}")

    def verilog(self, module="lr_image", split=False):
        """Verilog, plus the state of every bonded pin.

        With split there is no state and no tri-state. A pin is an input, an
        output and an enable. A LUT is an input with its value as an output,
        and a register is an input with its next value, clock and clear.
        """
        drives, state, ports = [], {}, []
        for place, pin in self.pin.items():
            block = "ioc " + place
            (data, flip), (enable, off) = (self.pad(place, "output"),
                                           self.pad(place, "enable"))
            if self.has(block, "fast_out"):
                if data is not None:
                    raise ImageError(f"{block} has two output inputs")
                data = self.fast(place)
            ports.append(f"input pin{pin}" if split else f"inout pin{pin}")
            if enable is None and off:
                state[pin] = "input"
                continue
            state[pin] = "output" if enable is None else "tristate"
            if data is None and enable is None and flip:
                state[pin] = "ground"
            value = f"{'~' if flip else ''}{data or chr(49) + chr(39) + 'b1'}"
            on = f"{'~' if off else ''}{enable or chr(49) + chr(39) + 'b1'}"
            if self.has(block, "open_drain"):
                on, value = f"{on} & ~({value})", "1'b0"
            if split:
                if state[pin] != "ground":
                    ports += [f"output out{pin}", f"output en{pin}"]
                    drives += [f"assign out{pin} = {value};",
                               f"assign en{pin} = {on};"]
            elif on == "1'b1":
                drives.append(f"assign pin{pin} = {value};")
            else:
                drives.append(f"assign pin{pin} = ({on}) ? {value} : 1'bz;")
        body, wires, at = [], [], 0
        while at < len(self.order):
            place, kind = self.order[at]
            at += 1
            name = self.cell(place, kind)
            if kind in "ck":
                if split:
                    ports += [f"input {name}", f"output d{name}"]
                else:
                    wires.append(f"wire {name};")
                body.append((self.lut if kind == "c" else self.carry)(
                    place, split))
                continue
            if split:
                ports += [f"input {name}", f"output d{name}",
                          f"output clk{name}", f"output clr{name}"]
            else:
                wires.append(f"reg {name} = 0;")
            body.append(self.register(place, split))
        for place in self.used:
            if state[self.pin[place]] == "input":
                state[self.pin[place]] = "read"
        looped = any(line.split(" ", 2)[1] in re.split(r"[ ,{}~]+", line)[4:]
                     for line in body if line.startswith("assign c_"))
        if looped and not split:
            # A LUT that reads itself is a latch. A shift by an unknown value is
            # unknown, but a mux of two equal values is not.
            wires.insert(0, MUX)
            body = [re.sub(r"= (16'h\w+) >> (\{.*\});", r"= lr_lut(\1, \2);",
                           line) for line in body]
        return "\n".join([f"module {module}({', '.join(ports)});", *wires,
                          *body, *drives, "endmodule", ""]), state


def decode(image, name="lr_image", split=False):
    part, zeros = read_pof(image)
    table = package(part)
    decoder = Decoder(Die(table["die"]), table, zeros)
    text, state = decoder.verilog(name, split)
    return part, text, state


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("--verilog", type=Path)
    args = parser.parse_args()
    try:
        part, text, state = decode(args.image.read_bytes())
    except ImageError as error:
        raise SystemExit(str(error))
    if args.verilog:
        args.verilog.write_text(text, encoding="utf-8", newline="\n")
    print(part, " ".join(f"{pin}={value}" for pin, value in state.items()
                         if value not in ("input", "ground")))


if __name__ == "__main__":
    main()

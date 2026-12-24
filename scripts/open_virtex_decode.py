#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Read a Virtex-generation .bit file back into a netlist.

Starts from the bytes: header, packets, checksums, frames, tile settings, wires.
It shares the published tile database and grid with the encoder, but no code
that packs, places, routes or writes images.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex_grid import database

COMMANDS = {0: "NULL", 1: "WCFG", 3: "LFRM", 5: "START", 7: "RCRC", 9: "SWITCH"}
REGISTERS = {0: "CRC", 1: "FAR", 2: "FDRI", 4: "CMD", 5: "CTL", 6: "MASK", 8: "LOUT", 9: "COR", 11: "FLR"}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def read_header(raw):
    """Fields a to d of a .bit file and the configuration data."""
    need(raw[:13] == bytes.fromhex("00090ff00ff00ff00ff0000001"), "not a .bit file")
    at, fields = 13, {}
    while True:
        key = chr(raw[at])
        if key == "e":
            size = int.from_bytes(raw[at + 1:at + 5], "big")
            body = raw[at + 5:]
            need(len(body) == size, "the .bit file has the wrong length")
            return fields, body
        need(key in "abcd", "damaged .bit header")
        size = int.from_bytes(raw[at + 1:at + 3], "big")
        fields[key] = raw[at + 3:at + 3 + size].rstrip(b"\0").decode("latin-1")
        at += 3 + size


def checksum(crc, register, words):
    """CRC-16 (x16 + x15 + x2 + 1), each word least significant bit first, then the register number."""
    table = checksum.table
    for word in words:
        for _ in range(4):
            crc = crc >> 8 ^ table[(crc ^ word) & 255]
            word >>= 8
        for k in range(4):
            crc = crc >> 1 ^ (0xA001 if (crc ^ register >> k) & 1 else 0)
    return crc


def make_table():
    table = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
        table.append(value)
    return table


checksum.table = make_table()


def read_packets(body):
    """[(register name, words)] in order. Checks every checksum on the way."""
    need(len(body) % 4 == 0, "the configuration data is not made of whole words")
    words = memoryview(body).cast("I") if sys.byteorder == "big" else None
    words = list(words) if words else [int.from_bytes(body[i:i + 4], "big") for i in range(0, len(body), 4)]
    need(words[:2] == [0xFFFFFFFF, 0xAA995566], "no synchronisation word")
    at, crc, last, checks, packets = 2, 0, None, 0, []
    while at < len(words):
        word = words[at]
        at += 1
        if word == 0:
            continue
        kind = word >> 29
        need(word >> 27 & 3 == 2, f"word {at - 1}: not a write packet")
        if kind == 1:
            last, count = word >> 13 & 0x3FFF, word & 0x7FF
            need(word & 0x1800 == 0, f"word {at - 1}: reserved bits are set")
        else:
            need(kind == 2 and last is not None, f"word {at - 1}: unknown packet")
            count = word & 0xFFFFF
        need(last in REGISTERS, f"word {at - 1}: unknown register {last}")
        data = words[at:at + count]
        need(len(data) == count, "the data ends inside a packet")
        at += count
        if last == 0 and count:
            need(count == 1 and data[0] == crc, f"checksum {data[0]:04X} should be {crc:04X}")
            crc, checks = 0, checks + 1
            packets.append(("CRC", data))
            continue
        if last != 8:
            crc = checksum(crc, last, data)
        if last == 4 and data == [7]:
            crc = 0
        if count:
            packets.append((REGISTERS[last], data))
    need(checks >= 2, "checksums are missing")
    return packets


def read_frames(grid, packets):
    """Frames as integers (bit 0 is the bottom of the column) and the other registers."""
    size = (grid.frame_bits + 31) // 32 + 1
    where = {a: i for i, a in enumerate(grid.far)}
    frames, registers = [None] * grid.frames, {}
    far, command, pending, loaded, started = 0, None, None, False, False
    pad = 32 * (size - 1) - grid.frame_bits

    def store(at, data):
        value = 0
        for word in data[:-1]:
            value = value << 32 | word
        need(value & ((1 << pad) - 1) == 0 and not data[-1], "padding bits are set")
        need(frames[at] is None, f"frame {at} is written twice")
        frames[at] = value >> pad

    for name, data in packets:
        if name == "CMD":
            command = COMMANDS.get(data[0])
            need(command, f"unknown command {data[0]}")
            started |= command == "START"
        elif name == "FAR":
            need(data[0] in where, f"unknown frame address {data[0]:08X}")
            far = where[data[0]]
        elif name == "FLR":
            need(data == [size - 1], "the frame length is for another device")
        elif name == "FDRI":
            if command == "LFRM":  # the last frame leaves the shift register
                need(not any(data) and len(data) == size, "unexpected data after the last frame")
                loaded = True
                continue
            need(command == "WCFG" and len(data) % size == 0, "frame data outside a write")
            pieces = [data[i:i + size] for i in range(0, len(data), size)]
            for piece in pieces[:-1]:  # the frame in the shift register follows with the next write
                store(far, piece)
                far += 1
            pending = far, pieces[-1]
        elif name in ("COR", "CTL", "MASK"):
            registers[name] = data[0]
    if pending and pending[0] < grid.frames and frames[pending[0]] is None:
        store(*pending)
    need(loaded and started, "the start-up sequence is incomplete")
    missing = sum(f is None for f in frames)
    need(not missing, f"{missing} frames are missing")
    return frames, registers


def part_of(text):
    """'2s50tq144' as in a .bit header -> ('xc2s50', 'tq144'). XA and XQ parts have the same text."""
    db = database()
    text = text.lower()
    for name in sorted(db["devices"], key=lambda n: (n[:2] != "xc", n)):
        for package in db["devices"][name]["bonds"]:
            if text in (name + package, name[2:] + package):
                return name, package
    raise ValueError(f"unknown part {text}")


class Index:
    """Look-up tables for one tile class."""
    def __init__(self, info):
        self.info, self.into, self.near, self.source = info, {}, {}, {}
        for target, bits, sources, off in info["mux"]:
            self.into.setdefault(target, []).append(("mux", bits, dict(zip(sources[1::2], sources[::2])), off))
        for target, source in info["wire"]:
            self.into.setdefault(target, []).append(("wire", source))
        for both, a, b, bit in info["switch"]:
            if both:
                self.near.setdefault(a, []).append((b, bit))
                self.near.setdefault(b, []).append((a, bit))
            else:
                self.into.setdefault(a, []).append(("switch", b, bit))
        for bel, item in info["bels"].items():
            for pin, wires in item["out"].items():
                for wire in wires:
                    self.source[wire] = bel, pin


class Image:
    """The netlist that a set of frames describes.

    A signal is '0', '1' or the name of a cell, with a leading ~ when inverted.
    `cells` maps names such as X3Y4.S0.F to (kind, {pin: signal or value}).
    """
    def __init__(self, grid, frames, loose=None):
        """`loose` is a list that collects floating block RAM inputs. Without it they are errors."""
        self.grid, self.frames, self.db, self.loose = grid, frames, grid.db, loose
        self.classes = {}
        self.values, self.touched, self.cells, self.queue, self.pads = {}, {}, {}, [], {}
        self.found, self.inputs, self.settings = {}, set(), {}
        self.partner = {}
        for tile in grid.tiles:
            if tile.kind not in self.classes:
                self.classes[tile.kind] = Index(self.db["tiles"][tile.kind])
            if tile.kind.startswith("IO"):
                self.partner[tile.kind.partition("_")[0], tile.col, tile.row] = tile
        for tile in grid.tiles:
            if tile.kind.startswith("IOB"):
                for bel in self.db["tiles"][tile.kind]["bels"]:
                    self.outputs(tile, bel)
        while self.queue:
            name, build, *rest = self.queue.pop()
            self.cells[name] = build(*rest)

    # Bits
    def value(self, tile):
        if id(tile) not in self.values:
            self.values[id(tile)] = self.grid.read(tile, self.frames)
        return self.values[id(tile)]

    def get(self, tile, bits, note=True):
        value, result = self.value(tile), 0
        for b in bits:
            result = result << 1 | (value >> b & 1 if b >= 0 else ~(value >> ~b) & 1)
            if note:
                self.touched[id(tile)] = self.touched.get(id(tile), 0) | 1 << max(b, ~b)
        return result

    def attribute(self, tile, bel, name, note=True):
        item = self.db["tiles"][tile.kind]["bels"][bel]
        if name in item["enum"]:
            bits, values = item["enum"][name]
            value = self.get(tile, bits, note)
            names = [k for k, v in values.items() if v == value]
            need(names, f"{tile} {bel}.{name} has the undefined value {value}")
            return names[0]
        return self.get(tile, item["bits"][name], note)

    # Wires
    def places(self, node):
        """(tile, class index, wire number in that class) for each name of a node."""
        for tile, wire in self.grid.uses(node):
            yield tile, self.classes[tile.kind], wire

    def origin(self, node):
        """Follow a wire back to the cell output that drives it: (tile, bel, pin), '1' or None (switched off)."""
        path = []
        while node not in self.found:
            path.append(node)
            need(len(path) < 2000, "routing loop")
            step = self.back(node)
            if step is None or isinstance(step, (str, tuple)):
                self.found[node] = step
                break
            need(step not in path, f"routing loop at {self.grid.name(step)}")
            node = step
        for passed in path:
            self.found[passed] = self.found[node]
        return self.found[node]

    def back(self, start):
        """One step: the node before this one, or the end of the path."""
        grid = self.grid
        if start not in grid.private and self.db["wires"][start % grid.count] == "PULLUP":
            return "1"
        before, active = {start: None}, []
        queue = [start]
        for node in queue:
            for tile, index, wire in self.places(node):
                for kind, *item in index.into.get(wire, ()):
                    if kind == "mux":
                        bits, sources, off = item
                        value = self.get(tile, bits)
                        if value == off:
                            active.append((node, None))
                        else:
                            need(value in sources, f"{grid.name(node)}: undefined selection {value}")
                            active.append((node, grid.wire_node(tile, sources[value])))
                    elif kind == "wire":
                        active.append((node, grid.wire_node(tile, item[0])))
                    elif self.get(tile, item[1:]):
                        active.append((node, grid.wire_node(tile, item[0])))
                if wire in index.source:
                    active.append((node, (tile, *index.source[wire])))
                for other, bit in index.near.get(wire, ()):
                    if self.get(tile, [bit], False):
                        node_b = grid.wire_node(tile, other)
                        if node_b not in before:
                            before[node_b] = node, tile, bit
                            queue.append(node_b)
                        else:
                            need(before[node] and before[node][0] == node_b, f"{grid.name(node)}: loop of switches")
        if not active and self.loose is not None and self.db["wires"][start % grid.count].startswith("BRAM"):
            self.loose.append(grid.name(start))
            return "0"
        if len(active) > 1:  # a multiplexer that is off does not drive
            active = [a for a in active if a[1] is not None] or active[:1]
        need(active, f"{grid.name(start)} has no driver")
        need(len(active) == 1, f"{grid.name(start)} has {len(active)} drivers")
        node, source = active[0]
        while before[node]:
            node, tile, bit = before[node]
            self.get(tile, [bit])
        return source

    # Cells
    def input(self, tile, bel, pin):
        """Signal at a cell input after its programmable inverter; None if the wire is switched off."""
        wire, *bits = self.db["tiles"][tile.kind]["bels"][bel]["in"][pin]
        start = self.origin(self.grid.wire_node(tile, wire))
        if start is None:
            return None
        invert = bool(bits and self.get(tile, bits))
        signal = start if isinstance(start, str) else self.output(*start)
        return flip(signal) if invert else signal

    def later(self, name, build, *rest):
        if name not in self.cells:
            self.cells[name] = None
            self.queue.append((name, build, *rest))
        return name

    def output(self, tile, bel, pin):
        site = f"X{tile.col}Y{tile.row}.{bel}"
        if bel.startswith("SLICE"):
            return self.slice_output(tile, bel, pin)
        if bel.startswith("IOI"):
            pad = pad_name(self.grid, tile, bel)
            if pin == "IQ":
                return self.later(site + ".FFI", self.io_register, tile, bel, "I")
            return self.pad_input(tile, bel, pad)
        if bel.startswith("GCLK_IOB"):
            south = tile.row == 0
            number = {(1, 0): 4, (1, 1): 5, (0, 0): 1, (0, 1): 0}[south, int(bel[-2])]
            need(self.attribute(tile, bel, "IBUF_MODE") != "NONE", f"{site}: the clock pad is off")
            self.settings[f"CLK{number}"] = {k: self.attribute(tile, bel, k) for k in ("IBUF_MODE", "DELAY")}
            self.inputs.add(f"CLK{number}")
            return f"PAD.CLK{number}"
        if bel.startswith("BUFGCE"):
            return self.later(site, self.generic, tile, bel)
        return self.later(site, self.generic, tile, bel) + "." + pin

    def generic(self, tile, bel):
        """Any other block: all inputs and all settings."""
        item = self.db["tiles"][tile.kind]["bels"][bel]
        pins = {pin: self.input(tile, bel, pin) for pin in item["in"]}
        pins.update({"=" + k: self.attribute(tile, bel, k) for k in [*item["bits"], *item["enum"]]})
        return bel.partition("[")[0], pins

    def slice_output(self, tile, bel, pin):
        site = f"X{tile.col}Y{tile.row}.{bel}"
        if pin in ("XQ", "YQ"):
            return self.later(f"{site}.FF{pin[0]}", self.register, tile, bel, pin[0])
        if pin == "XB":
            return self.carry(tile, bel, "F")
        if pin == "YB":
            return self.carry(tile, bel, "G") if self.attribute(tile, bel, "YBMUX") == "GCY" else self.input(tile, bel, "BY")
        half = "F" if pin == "X" else "G"
        choice = self.attribute(tile, bel, "FXMUX" if pin == "X" else "GYMUX")
        if choice == half:
            return self.table(tile, bel, half)
        if choice in ("F5", "F6"):
            return self.later(f"{site}.{choice}", self.wide, tile, bel, choice)
        return self.later(f"{site}.{half}XOR", self.xor, tile, bel, half)

    def table(self, tile, bel, half):
        return self.later(f"X{tile.col}Y{tile.row}.{bel}.{half}", self.lut, tile, bel, half)

    def lut(self, tile, bel, half):
        site = f"X{tile.col}Y{tile.row}.{bel}"
        modes = [n for n in (half + "_RAM_ENABLE", half + "_SHIFT_ENABLE") if self.attribute(tile, bel, n, False)]
        init = self.attribute(tile, bel, half)
        pins = {f"A{i}": self.input(tile, bel, f"{half}{i}") for i in range(1, 5)}
        if modes:
            pins.update({"WCLK": self.input(tile, bel, "CLK"), "WE": self.input(tile, bel, "SR"),
                         "BX": self.input(tile, bel, "BX"), "BY": self.input(tile, bel, "BY")})
            for name in ("F_RAM_ENABLE", "G_RAM_ENABLE", "F_SHIFT_ENABLE", "G_SHIFT_ENABLE", "WA4_ENABLE", "DIF_MUX"):
                pins["=" + name] = self.attribute(tile, bel, name)
        for i in range(4):
            if pins[f"A{i + 1}"] is None:
                need(modes or all((init >> k & 1) == (init >> (k ^ 1 << i) & 1) for k in range(16)),
                     f"{site}.{half} depends on input {i + 1}, which is off")
        return ("RAM" if modes else "LUT"), {**pins, "=INIT": init}

    def start(self, tile, bel):
        """What enters the carry chain of this slice."""
        if self.attribute(tile, bel, "CYINIT") == "BX":
            return self.input(tile, bel, "BX")
        below = [t for t, _ in self.grid.at.get(self.grid.cell(tile.col, tile.row - 1), ()) if t.kind == "CLB"]
        need(below, f"{tile}: the carry chain starts outside the array")
        return self.carry(below[0], bel, "G")

    def carry(self, tile, bel, half):
        return self.later(f"X{tile.col}Y{tile.row}.{bel}.{half}CY", self.carry_mux, tile, bel, half)

    def carry_mux(self, tile, bel, half):
        before = self.start(tile, bel) if half == "F" else self.carry(tile, bel, "F")
        if self.attribute(tile, bel, "CYSEL" + half) == "CONST_1":
            return "MUXCY", {"S": "1", "CI": before, "DI": "0"}
        source = self.attribute(tile, bel, "CY0")
        pins = {"S": self.table(tile, bel, half), "CI": before}
        if source == "PROD":
            pins["DI"] = "and"
            pins["DI0"], pins["DI1"] = self.input(tile, bel, half + "1"), self.input(tile, bel, half + "2")
        else:
            pins["DI"] = self.input(tile, bel, half + "1") if source == "F1_G1" else source[-1]
        return "MUXCY", pins

    def xor(self, tile, bel, half):
        before = self.start(tile, bel) if half == "F" else self.carry(tile, bel, "F")
        return "XORCY", {"LI": self.table(tile, bel, half), "CI": before}

    def wide(self, tile, bel, kind):
        site = f"X{tile.col}Y{tile.row}."
        if kind == "F5":
            return "MUXF5", {"F": self.table(tile, bel, "F"), "G": self.table(tile, bel, "G"),
                             "S": self.input(tile, bel, "BX")}
        other = "SLICE[1]" if bel == "SLICE[0]" else "SLICE[0]"
        return "MUXF6", {"own": self.later(f"{site}{bel}.F5", self.wide, tile, bel, "F5"),
                         "other": self.later(f"{site}{other}.F5", self.wide, tile, other, "F5"),
                         "S": self.input(tile, bel, "BY")}

    def register(self, tile, bel, which):
        a = lambda name: self.attribute(tile, bel, name)
        by_pass = {"X": "BX", "Y": "BY"}[which]
        data = self.input(tile, bel, by_pass) if a(f"D{which}MUX") == by_pass else \
            self.slice_output(tile, bel, which)
        need(a("FF_SR_ENABLE"), f"{tile} {bel}: set/reset is disconnected")
        return "FF", {"D": data, "C": self.input(tile, bel, "CLK"), "CE": self.input(tile, bel, "CE"),
                      "SR": self.input(tile, bel, "SR"), "REV": self.input(tile, bel, "BY") if a("FF_REV_ENABLE") else "0",
                      "=INIT": a(f"FF{which}_INIT"), "=SYNC": a("FF_SR_SYNC"), "=LATCH": a("FF_LATCH")}

    # Pads
    def pad_input(self, tile, bel, pad):
        iob = self.partner["IOB", tile.col, tile.row]
        buffer = bel.replace("IOI", "IOB")
        need(self.attribute(iob, buffer, "IBUF_MODE") != "NONE", f"{pad}: the input buffer is off")
        item = self.db["tiles"][iob.kind]["bels"][buffer]
        for name in [*item["bits"], *item["enum"]]:
            if not name.startswith("MUX"):
                self.attribute(iob, buffer, name)
        self.settings[pad] = {"I_DELAY_ENABLE": self.attribute(tile, bel, "I_DELAY_ENABLE")}
        self.inputs.add(pad)
        return "PAD." + pad

    def outputs(self, tile, bel):
        """The output side of one pad."""
        drive = self.attribute(tile, bel, "PDRIVE", False) | self.attribute(tile, bel, "NDRIVE", False)
        pad = pad_name(self.grid, tile, bel)
        item = self.db["tiles"][tile.kind]["bels"][bel]
        config = {k: self.attribute(tile, bel, k, False) for k in [*item["bits"], *item["enum"]]}
        self.pads[pad] = "", None, None, config
        if not drive:
            return
        for name in config:
            self.attribute(tile, bel, name)
        ioi = self.partner["IO", tile.col, tile.row]
        logic, signals = bel.replace("IOB", "IOI"), []
        for pin in "OT":
            mode = self.attribute(ioi, logic, "MUX_" + pin)
            need(mode == config["MUX_" + pin], f"{pad}: the two halves of the {pin} multiplexer differ")
            signals.append(self.input(ioi, logic, pin) if mode == pin else
                           self.later(f"X{tile.col}Y{tile.row}.{logic}.FF{pin}", self.io_register, ioi, logic, pin))
        self.pads[pad] = "out", *signals, config

    def io_register(self, tile, bel, which):
        a = lambda name: self.attribute(tile, bel, f"FF{which}_{name}")
        data = self.pad_input(tile, bel, pad_name(self.grid, tile, bel)) if which == "I" else self.input(tile, bel, which)
        delay = a("DELAY_ENABLE") if which == "I" else 0
        return "FF", {"D": data, "C": self.input(tile, bel, which + "CLK"), "CE": self.input(tile, bel, which + "CE"),
                      "SR": self.input(tile, bel, "SR") if a("SR_ENABLE") else "0", "REV": "0",
                      "=INIT": a("INIT"), "=SYNC": a("SR_SYNC"), "=LATCH": a("LATCH"), "=DELAY": delay}

    # Account for every bit
    def leftovers(self):
        """Tiles that differ from their unused state in bits that no followed path explains."""
        result, rest = [], list(self.frames)
        blank = {k: int(v, 16) for k, v in self.db["blank"].items()}
        for tile in self.grid.tiles + self.grid.parked:
            if tile.rects:
                self.grid.write(tile, self.grid.read(tile, rest) ^ blank_of(self.db, blank, tile), rest)
        for tile in self.grid.tiles:
            if id(tile) in self.touched:
                self.grid.write(tile, self.grid.read(tile, rest) & ~self.touched[id(tile)], rest)
        for tile in self.grid.tiles + self.grid.parked:
            if tile.rects:
                value = self.grid.read(tile, rest)
                if value:
                    result.append((tile, value))
                    self.grid.write(tile, 0, rest)
        result += [(f"frame {i}, outside every tile", value) for i, value in enumerate(rest) if value]
        return result


def blank_of(db, blank, tile):
    return blank.get(tile.kind, 0)


def flip(signal):
    if signal in ("0", "1"):
        return "10"[int(signal)]
    return signal[1:] if signal.startswith("~") else "~" + signal


def pad_name(grid, tile, bel):
    side = "W" if tile.col == 0 else "E" if tile.col == grid.columns - 1 else "S" if tile.row == 0 else "N"
    return f"IOB_{side}{tile.row if side in 'WE' else tile.col}_{bel[4]}"


def verilog(image, ports, name="chip", models=None):
    """Simulation model of a decoded image. `ports` maps port names to pads (IOB_W3_1 or CLK4).

    `models`: {kind of cell: function (cell, pins, net) that gives its lines}, before the ones below.
    """
    lines, names = [], {}

    def net(signal):
        if signal is None:
            return "1'b0"  # a wire that is off; the decoder made sure that nothing depends on it
        if signal in ("0", "1"):
            return "1'b" + signal
        if signal.startswith("~"):
            return "~" + net(signal[1:])
        if signal not in names:
            names[signal] = f"n{len(names)}"
        return names[signal]
    used = {}
    for port, pad in ports.items():
        kind, data, off, _ = image.pads.get(pad, ("", None, None, None))
        port = "\\" + port + " "
        used[port] = "inout" if kind and "PAD." + pad in image_inputs(image) else "output" if kind else "input"
        if kind:
            lines.append(f"assign {port} = {net(off)} ? 1'bz : {net(data)};" if off != "0" else
                         f"assign {port} = {net(data)};")
        if "PAD." + pad in image_inputs(image):
            lines.append(f"assign {net('PAD.' + pad)} = {port};")
    for cell, (kind, p) in image.cells.items():
        o = net(cell)
        if kind in (models or {}):
            lines += models[kind](cell, p, net)
        elif kind == "LUT":
            lines.append(f"assign {o} = 16'h{p['=INIT']:04x} >> {{{','.join(net(p[f'A{i}']) for i in (4, 3, 2, 1))}}};")
        elif kind == "MUXCY":
            data = f"({net(p['DI0'])} & {net(p['DI1'])})" if p["DI"] == "and" else net(p["DI"])
            lines.append(f"assign {o} = {net(p['S'])} ? {net(p['CI'])} : {data};")
        elif kind == "XORCY":
            lines.append(f"assign {o} = {net(p['LI'])} ^ {net(p['CI'])};")
        elif kind == "MUXF5":
            lines.append(f"assign {o} = {net(p['S'])} ? {net(p['F'])} : {net(p['G'])};")
        elif kind == "MUXF6":
            lines.append(f"assign {o} = {net(p['S'])} ? {net(p['own'])} : {net(p['other'])};")
        elif kind == "BUFGCE":
            need(p["CE"] == "1", f"{cell}: gated clock buffers are not modelled")
            lines.append(f"assign {o} = {net(p['I'])};")
        elif kind == "FF":
            lines.append(f"reg r{o} = {p['=INIT']}; assign {o} = r{o};")
            pins = {k: net(p[k]) for k in ("D", "C", "CE", "SR", "REV")}
            body = f"if ({pins['CE']}) r{o} <= {pins['D']};"
            level = p.get("=SRVAL", p["=INIT"])  # Virtex has one setting for both
            sets = [(pins[k], v) for k, v in (("SR", level), ("REV", 1 - level)) if p[k] != "0"]
            # Clear beats set when both are active.
            for level, value in sorted(sets, key=lambda x: -x[1]):
                body = f"if ({level}) r{o} <= {value}; else " + body
            if p["=LATCH"]:
                head = "always @*"
                body = body.replace(f"if ({pins['CE']}) r", f"if ({pins['C']} & {pins['CE']}) r")
            else:
                edge = "" if p["=SYNC"] else "".join(
                    " or " + (f"negedge {s[1:]}" if s[0] == "~" else f"posedge {s}") for s, _ in sets)
                head = f"always @({'neg' if pins['C'][0] == '~' else 'pos'}edge {pins['C'].lstrip('~')}{edge})"
            lines.append(f"{head} {body}")
        elif kind == "BRAM":
            lines += block_ram(cell, p, net)
        else:
            raise ValueError(f"{cell}: no simulation model for {kind}")
    ports = ",\n  ".join(f"{way} {port}" for port, way in used.items())
    wires = "".join(f"wire {n};\n" for n in names.values())
    return f"module {name}(\n  {ports});\n{wires}" + "\n".join(lines) + "\nendmodule\n"


def image_inputs(image):
    return {"PAD." + pad for pad in image.inputs}


def block_ram(cell, p, net):
    """4096 bits, two ports, 1 to 16 bits wide each; a write shows the new data."""
    m = "m_" + net(cell + ".DOA[0]")
    lines = [f"reg [4095:0] {m} = 4096'h{p['=INIT']:x};"]
    for side in "AB":
        width = int(p["=DATA_WIDTH_" + side][1:])
        low = width.bit_length() - 1
        bus = lambda pin, n: "{" + ",".join(net(p[f"{pin}{side}[{i}]"]) for i in reversed(range(n))) + "}"
        address = "{" + ",".join(net(p[f"ADDR{side}[{i}]"]) for i in reversed(range(12 - low))) + f"{',' * bool(low)}" + \
            (f"{low}'b0" if low else "") + "}"
        q = f"{m}_{side}"
        lines.append(f"reg [{width - 1}:0] {q} = 0; wire [11:0] {q}_a = {address}; wire [{width - 1}:0] {q}_d = {bus('DI', width)};")
        clock = net(p["CLK" + side])
        lines.append(f"always @({'neg' if clock[0] == '~' else 'pos'}edge {clock.lstrip('~')}) if ({net(p['EN' + side])}) begin "
                     f"if ({net(p['WE' + side])}) {m}[{q}_a +: {width}] <= {q}_d; "
                     f"{q} <= {net(p['RST' + side])} ? {width}'b0 : {net(p['WE' + side])} ? {q}_d : {m}[{q}_a +: {width}]; end")
        lines += [f"assign {net(f'{cell}.DO{side}[{i}]')} = {q}[{i}];" for i in range(width)]
    return lines

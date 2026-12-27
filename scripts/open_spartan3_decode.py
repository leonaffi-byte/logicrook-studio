#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Read a Spartan-3, 3E, 3A, 3AN or 3A DSP configuration image back into a netlist.

Starts from the bytes: header, packets, checksums, frames, tile settings, wires.
It shares the published tile database and grid with the encoder, but no code that
packs, places, routes or writes images.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_spartan3_grid import database, pads_of, spartan3_grid
from open_virtex_decode import Image, Index, checksum, flip, need, read_header

COMMANDS = {0: "NULL", 1: "WCFG", 2: "MFWR", 3: "DGHIGH", 5: "START", 7: "RCRC", 8: "AGHIGH", 9: "SWITCH",
            10: "GRESTORE", 11: "SHUTDOWN", 13: "DESYNCH"}
OLD = {0: "CRC", 1: "FAR", 2: "FDRI", 4: "CMD", 5: "CTL0", 6: "MASK", 8: "LOUT", 9: "COR0", 10: "MFWR", 11: "FLR", 14: "IDCODE"}
NEW = {0: "CRC", 1: "FAR", 3: "FDRI", 5: "CMD", 6: "CTL0", 7: "MASK", 10: "COR1", 11: "COR2", 12: "POWERDOWN",
       13: "FLR", 14: "IDCODE", 16: "HC_OPT", 19: "GENERAL1", 20: "GENERAL2", 21: "MODE", 22: "PU_GWE",
       23: "PU_GTS", 24: "MFWR", 25: "CCLK_FREQUENCY", 26: "SEU_OPT", 27: "RBCRC_SW"}
OFF_OLD, OFF_NEW = 0xDEFC, 0x9876DEFC  # these replace the checksum when the check is off


def checksum_old(crc, register, words):
    """CRC-16 (x16 + x15 + x2 + 1) over each word and the five bits of its register number."""
    table = checksum.table
    for word in words:
        for _ in range(4):
            crc = crc >> 8 ^ table[(crc ^ word) & 255]
            word >>= 8
        for k in range(5):
            crc = crc >> 1 ^ (0xA001 if (crc ^ register >> k) & 1 else 0)
    return crc


def checksum_new(crc, register, words):
    """22 bits; moves by one place for each word of register number and 16 data bits."""
    register <<= 16
    for word in words:
        crc <<= 1
        crc = (crc ^ 0x409081 if crc & 0x400000 else crc) ^ word ^ register
    return crc


def read_packets(body):
    """(is Spartan-3A, [(register name, words)]) in order; no-operations are ('NOP', []).

    Checks every checksum on the way. An image can switch the check off (COR0 bit 29,
    COR1 bit 4); then a fixed value has to stand in the place of each checksum.
    """
    need(len(body) % 2 == 0, "the configuration data is not made of whole words")
    if body[:8] == bytes.fromhex("ffffffffaa995566"):
        return False, read_old(body)
    need(body[:34] == b"\xff" * 32 + b"\xaa\x99", "no synchronisation word")
    return True, read_new(body)


def read_old(body):
    need(len(body) % 4 == 0, "the configuration data is not made of whole words")
    words = [int.from_bytes(body[i:i + 4], "big") for i in range(8, len(body), 4)]
    at, crc, last, checks, packets, off = 0, 0, None, 0, [], False
    while at < len(words):
        word = words[at]
        at += 1
        if word == 0x20000000:
            packets.append(("NOP", []))
            continue
        if word >> 29 == 1:
            need(word >> 27 & 3 == 2 and word & 0x1800 == 0, f"word {at + 1}: not a write packet")
            last, count = word >> 13 & 0x3FFF, word & 0x7FF
            if not count:
                need(last == 2 and at < len(words) and words[at] >> 27 == 10, f"word {at + 1}: empty packet")
                continue
        else:
            need(word >> 27 == 10 and last == 2, f"word {at + 1}: unknown packet {word:08X}")
            count, last = word & 0x7FFFFFF, 2
            need(count, f"word {at + 1}: empty packet")
        need(last in OLD, f"word {at + 1}: unknown register {last}")
        data = words[at:at + count]
        need(len(data) == count, "the data ends inside a packet")
        at += count
        if last == 0:
            need(count == 1 and data[0] == (OFF_OLD if off else crc), f"checksum {data[0]:04X} should be {crc:04X}")
            crc, checks = 0, checks + 1
        elif last != 8:  # LOUT does not count
            crc = 0 if last == 4 and data == [7] else checksum_old(crc, last, data)
            off |= last == 9 and bool(data[0] >> 29 & 1)
        packets.append((OLD[last], data))
        if last == 2:  # a checksum follows without a header
            need(at < len(words) and words[at] == (OFF_OLD if off else crc), "wrong checksum after the frame data")
            at, crc, checks = at + 1, 0, checks + 1
    need(checks >= 2, "checksums are missing")
    return packets


def read_new(body):
    words = [int.from_bytes(body[i:i + 2], "big") for i in range(34, len(body), 2)]
    at, crc, checks, packets, off = 0, 0, 0, [], False
    while at < len(words):
        word = words[at]
        at += 1
        if word == 0x2000:
            packets.append(("NOP", []))
            continue
        register, count = word >> 5 & 63, word & 31
        if word >> 11 == 10:
            need(count == 0 and register == 3 and at + 2 <= len(words), f"word {at + 16}: unknown long packet")
            count = words[at] << 16 | words[at + 1]
            at += 2
        else:
            need(word >> 11 == 6, f"word {at + 16}: unknown packet {word:04X}")
        need(register in NEW and count, f"word {at + 16}: unknown register {register}")
        data = words[at:at + count]
        need(len(data) == count, "the data ends inside a packet")
        at += count
        if register == 0:
            need(count == 2 and data[0] << 16 | data[1] == (OFF_NEW if off else crc),
                 f"wrong checksum, it should be {crc:06X}")
            checks += 1
        else:
            crc = 0 if register == 5 and data == [7] else checksum_new(crc, register, data)
            off |= register == 10 and bool(data[0] >> 4 & 1)
        packets.append((NEW[register], data))
    need(checks >= 2, "checksums are missing")
    return packets


def read_frames(grid, packets):
    """(frames, registers). A frame is an integer whose bit 0 is the bottom of the column."""
    unit = 16 if grid.new else 32
    size = grid.frame_bits // unit
    where = {a: i for i, a in enumerate(grid.far)}
    frames, registers = [None] * grid.frames, {}
    far, command, held, order, compressed, waiting = 0, None, None, [], False, None

    def store(at, value):
        need(at < grid.frames, "frame data after the last frame")
        need(frames[at] is None, f"frame {at} is written twice")
        frames[at] = value
    for name, data in packets:
        if name == "CMD":
            need(len(data) == 1 and data[0] in COMMANDS, f"unknown command {data}")
            command = COMMANDS[data[0]]
            order.append(command)
        elif name == "FAR":
            need(len(data) == (2 if grid.new else 1), f"unexpected FAR length {len(data)}")
            address = data[0] << 16 | data[1] if grid.new else data[0]
            need(address in where, f"unknown frame address {address:08X}")
            far, waiting = where[address], None
        elif name == "FLR":
            need(data == [size - 1], "the frame length is for another device")
        elif name == "FDRI":
            need(command == "WCFG" and data and len(data) % size == 0, "frame data outside a write")
            raw = b"".join(w.to_bytes(unit // 8, "big") for w in data)
            step = size * unit // 8
            pieces = [int.from_bytes(raw[i:i + step], "big") for i in range(0, len(raw), step)]
            # The last frame of a packet goes to the device when the next one arrives, if there is no new address.
            for value in ([] if waiting is None else [waiting]) + pieces[:-1]:
                store(far, value)
                far += 1
            held = waiting = pieces[-1]
        elif name == "MFWR":
            need(command == "MFWR" and not any(data) and held is not None, "a repeated frame without data")
            store(far, held)
            compressed = True
        elif name == "LOUT":  # a debug image names the address of every frame
            need(len(data) == 1 and (not order or far < grid.frames and data == [grid.far[far]]),
                 f"frame {far} is called {data[0]:08X}" if data else f"empty LOUT at frame {far}")
            registers["debug"] = 1
        elif name not in ("CRC", "NOP"):
            need(len(data) in (1, 2), f"unexpected {name} length {len(data)}")
            registers.setdefault(name, data[0] if len(data) == 1 else data[0] << 16 | data[1])
    need(bool(order) and order[0] == "RCRC" and (
         order[-3:] == ["DGHIGH", "START", "DESYNCH"] or
         order[-4:] == ["DGHIGH", "GRESTORE", "START", "DESYNCH"]),
         f"the start-up sequence is wrong: {order}")
    missing = sum(f is None for f in frames)
    need(not missing, f"{missing} frames are missing")
    need(compressed or not held, "the padding frame is not empty")
    registers["compressed"] = int(compressed)
    return frames, registers


def part_of(text, db):
    """'3s50tq144' as in a .bit header -> ('xc3s50', 'tq144')."""
    text = text.lower()
    for name in sorted(db["devices"], key=lambda n: (n[:2] != "xc", n)):
        for package in db["devices"][name]["bonds"]:
            if text in (name + package, name[2:] + package):
                return name, package
    raise ValueError(f"unknown part {text}")


def load(raw, db=None):
    """(grid, frames, registers, header, packets) of a .bit file, or of plain configuration
    data, whose device follows from its identification code."""
    need(len(raw) <= 32 * 1024 * 1024, "bitstream exceeds 32 MiB limit")
    db = db or database()
    fields, body = read_header(raw) if raw[:2] == b"\0\x09" else ({}, raw)
    _, packets = read_packets(body)
    code = next((data for name, data in packets if name == "IDCODE"), None)
    need(code is not None and len(code) in (1, 2), "missing or malformed IDCODE")
    code = f"0b{code[0] << 16 | code[1] if len(code) == 2 else code[0]:032b}"
    if fields:
        device = part_of(fields["b"], db)[0]
        need(db["devices"][device]["data"]["IDCODE"] == code, "the identification code is for another device")
    else:
        device = min((n for n, d in db["devices"].items() if d["data"]["IDCODE"] == code), 
                     key=lambda n: (n[:2] != "xc", len(n), n), default=None)
        need(device, "unknown identification code")
    grid = spartan3_grid(device, db)
    return (grid, *read_frames(grid, packets), fields, packets)


class Index3(Index):
    def __init__(self, info):
        super().__init__(info)
        self.invert = {target: (source, bit) for target, source, bit in info["inv"]}


class Image3(Image):
    """The netlist of a Spartan-3 image. See `Image` for the form of signals and cells."""
    def __init__(self, grid, frames):
        self.grid, self.frames, self.db, self.loose = grid, frames, grid.db, None
        self.classes = {k: Index3(grid.db["tiles"][k]) for k in {t.kind for t in grid.tiles}}
        self.values, self.touched, self.cells, self.queue, self.pads = {}, {}, {}, [], {}
        self.found, self.inputs, self.settings, self.memory = {}, set(), {}, set()
        self.inverted = {w % grid.count for index in self.classes.values() for w in index.invert}
        self.logic = {(t.col, t.row): t for t in grid.tiles if t.kind == "CLB"}
        self.place = pads_of(grid)
        self.pad_of = {(id(ioi), logic): name for name, (_, _, ioi, logic) in self.place.items()}
        for name in self.place:
            self.outputs(name)
        while self.queue:
            name, build, *rest = self.queue.pop()
            self.cells[name] = build(*rest)

    def input(self, tile, bel, pin):
        item = self.db["tiles"][tile.kind]["bels"][bel]
        wire, *bits = item["in"][pin]
        node = self.grid.wire_node(tile, wire)
        invert = (pin in item.get("fixed", ())) ^ bool(bits and self.get(tile, bits))
        if wire % self.grid.count in self.inverted:
            for other, index, number in self.places(node):
                if number in index.invert:
                    source, bit = index.invert[number]
                    invert ^= bool(self.get(other, [bit]))
                    node = self.grid.wire_node(other, source)
                    break
        start = self.origin(node)
        if start is None:
            return None
        signal = start if isinstance(start, str) else self.output(*start)
        return flip(signal) if invert else signal

    def output(self, tile, bel, pin):
        site = f"X{tile.col}Y{tile.row}.{bel}"
        if bel.startswith("SLICE"):
            return self.slice_output(tile, bel, pin)
        if bel.startswith("IOI"):
            if pin in ("I", "CLKPAD"):
                return self.pad_input(tile, bel)
            if pin in ("IQ1", "IQ2"):
                return self.later(f"{site}.FFI{pin[2]}", self.io_register, tile, bel, "I", pin[2])
        if bel.startswith("BUFGMUX"):
            return self.later(site, self.clock, tile, bel)
        return self.later(site, self.generic, tile, bel) + "." + pin

    def clock(self, tile, bel):
        """A clock multiplexer; with a constant selection it is a plain buffer."""
        select, stop = self.input(tile, bel, "S"), self.attribute(tile, bel, "INIT_OUT")
        if select in ("0", "1"):
            return "BUFGCE", {"I": self.input(tile, bel, "I" + select), "CE": "1", "=INIT_OUT": stop}
        return "BUFGMUX", {"S": select, "I0": self.input(tile, bel, "I0"), "I1": self.input(tile, bel, "I1"),
                           "=INIT_OUT": stop}

    # Slices. Number 0 and 1 are below 2 and 3; the carry goes 0, 2, next cell 0 and 1, 3, next cell 1.
    def slice_output(self, tile, bel, pin):
        site = f"X{tile.col}Y{tile.row}.{bel}"
        self.memory_half(tile, bel, "F")
        if pin in ("XQ", "YQ"):
            return self.later(f"{site}.FF{pin[0]}", self.register, tile, bel, pin[0])
        half = "F" if pin[0] == "X" else "G"
        if pin in ("XB", "YB"):
            if int(bel[6]) % 2 == 0 and self.attribute(tile, bel, pin + "MUX") != half + "CY":
                return self.table(tile, bel, half) + ".MC15"
            return self.carry(tile, bel, half)
        choice = self.attribute(tile, bel, "FXMUX" if half == "F" else "GYMUX")
        if choice == half:
            return self.table(tile, bel, half)
        if choice in ("F5", "FX"):
            return self.later(f"{site}.{choice}", self.wide, tile, bel, choice)
        return self.later(f"{site}.{half}XOR", self.xor, tile, bel, half)

    def memory_half(self, tile, bel, half):
        """Is this half memory? Only slices 0 and 2 can be.

        A table is plain logic when its memory mode is off and SR works as set/reset. In all vendor
        images the shift setting stays on in logic slices; it only acts when SR is the write enable.
        """
        if int(bel[6]) % 2:
            return False
        modes = {h: self.attribute(tile, bel, h + "_RAM_ENABLE") for h in "FG"}
        writes = not self.attribute(tile, bel, "FF_SR_ENABLE")
        if writes or any(modes.values()):
            self.memory.add(f"X{tile.col}Y{tile.row}.{bel}")
        return bool(modes[half] or writes)

    def lut(self, tile, bel, half):
        """A memory table comes with every setting of the memory."""
        item = self.db["tiles"][tile.kind]["bels"][bel]
        init = self.attribute(tile, bel, half)
        pins = {f"A{i}": self.input(tile, bel, f"{half}{i}") for i in range(1, 5)}
        modes = self.memory_half(tile, bel, half)
        if modes:
            pins.update({k: self.input(tile, bel, k) for k in ("CLK", "SR", "BX", "BY")})
            for name in ("F_RAM_ENABLE", "G_RAM_ENABLE", "F_SHIFT_ENABLE", "G_SHIFT_ENABLE", "FF_SR_ENABLE",
                         "DIF_MUX", "DIG_MUX", "SLICEWE0USED", "SLICEWE1USED"):
                if name in item["bits"] or name in item["enum"]:
                    pins["=" + name] = self.attribute(tile, bel, name)
        for i in range(4):
            if pins[f"A{i + 1}"] is None:
                need(modes or all((init >> k & 1) == (init >> (k ^ 1 << i) & 1) for k in range(16)),
                     f"{tile} {bel}.{half} depends on input {i + 1}, which is off")
        return ("RAM" if modes else "LUT"), {**pins, "=INIT": init}

    def start(self, tile, bel):
        if self.attribute(tile, bel, "CYINIT") == "BX":
            return self.input(tile, bel, "BX")
        number = int(bel[6])
        below = tile if number > 1 else self.logic.get((tile.col, tile.row - 1))
        need(below, f"{tile} {bel}: the carry chain starts outside the array")
        return self.carry(below, f"SLICE[{number ^ 2}]", "G")

    def carry_mux(self, tile, bel, half):
        self.memory_half(tile, bel, half)
        before = self.start(tile, bel) if half == "F" else self.carry(tile, bel, "F")
        if self.attribute(tile, bel, "CYSEL" + half) == "CONST_1":
            return "MUXCY", {"S": "1", "CI": before, "DI": "0"}
        source = self.attribute(tile, bel, "CY0" + half)
        pins = {"S": self.table(tile, bel, half), "CI": before}
        if source == "PROD":
            pins.update(DI="and", DI0=self.input(tile, bel, half + "1"), DI1=self.input(tile, bel, half + "2"))
        else:
            pins["DI"] = source[-1] if source.startswith("CONST") else self.input(tile, bel, source)
        return "MUXCY", pins

    def wide(self, tile, bel, kind):
        if kind == "F5":
            return "MUXF5", {"F": self.table(tile, bel, "F"), "G": self.table(tile, bel, "G"),
                             "S": self.input(tile, bel, "BX")}
        number = int(bel[6])
        above = self.logic.get((tile.col, tile.row + 1)) if number == 3 else tile
        need(above, f"{tile} {bel}: the wide multiplexer reaches outside the array")
        a, b, inner = [(0, 2, "F5"), (1, 3, "F5"), (0, 1, "FX"), (2, 2, "FX")][number]
        first, second = (self.later(f"X{t.col}Y{t.row}.SLICE[{k}].{inner}", self.wide, t, f"SLICE[{k}]", inner)
                         for t, k in ((tile, a), (above, b)))
        return "MUXF6", {"own": first, "other": second, "S": self.input(tile, bel, "BY")}

    def register(self, tile, bel, which):
        a = lambda name: self.attribute(tile, bel, name)
        direct = "B" + which
        data = self.input(tile, bel, direct) if a(f"D{which}MUX") == direct else self.slice_output(tile, bel, which)
        reset = int(bel[6]) % 2 or a("FF_SR_ENABLE")
        clock = self.input(tile, bel, "CLK")
        if a("FF_LATCH"):  # a latch is open while its clock pin is low; "C" of a latch is the level that opens it
            clock = flip(clock)
        return "FF", {"D": data, "C": clock, "CE": self.input(tile, bel, "CE"),
                      "SR": self.input(tile, bel, "SR") if reset else "0",
                      "REV": self.input(tile, bel, "BY") if a("FF_REV_ENABLE") else "0",
                      "=INIT": a(f"FF{which}_INIT"), "=SRVAL": a(f"FF{which}_SRVAL"),
                      "=SYNC": a("FF_SR_SYNC"), "=LATCH": a("FF_LATCH")}

    # Pads
    def pad_settings(self, name, note):
        """Every setting of a pad; those of its logic have the prefix IOI."""
        iob, buffer, ioi, logic = self.place[name]
        config = {}
        for tile, bel, prefix in ((iob, buffer, ""), (ioi, logic, "IOI.")):
            item = self.db["tiles"][tile.kind]["bels"][bel]
            config.update((prefix + k, self.attribute(tile, bel, k, note)) for k in [*item["bits"], *item["enum"]])
        return config

    def pad_input(self, tile, bel):
        pad = self.pad_of[id(tile), bel]
        if pad not in self.inputs:
            config = self.pad_settings(pad, True)
            need(config["IBUF_MODE"] != "NONE", f"{pad}: the input buffer is off")
            self.inputs.add(pad)
            self.settings[pad] = {"I_DELAY_ENABLE": config["IOI.I_DELAY_ENABLE"]}
        return "PAD." + pad

    def outputs(self, name):
        iob, buffer, ioi, logic = self.place[name]
        config = self.pad_settings(name, False)
        self.pads[name] = "", None, None, config
        if not config.get("OUTPUT_ENABLE"):
            return
        self.pad_settings(name, True)
        signals = []
        for pin in "OT":
            mode = config["IOI.MUX_" + pin]
            need(mode != "NONE", f"{name}: the {pin} multiplexer is off")
            site = f"X{ioi.col}Y{ioi.row}.{logic}."
            signals.append(self.input(ioi, logic, mode) if mode[0] == pin else
                           self.later(site + mode, self.double, ioi, logic, pin) if mode.endswith("DDR") else
                           self.later(site + mode, self.io_register, ioi, logic, pin, mode[-1]))
        self.pads[name] = "out", *signals, config

    def double(self, tile, bel, which):
        site = f"X{tile.col}Y{tile.row}.{bel}.FF{which}"
        return "DDR", {f"D{k}": self.later(site + k, self.io_register, tile, bel, which, k) for k in "12"}

    def io_register(self, tile, bel, which, number):
        a = lambda name: self.attribute(tile, bel, name)
        item, group, own = self.db["tiles"][tile.kind]["bels"][bel], f"FF{which}_", f"FF{which}{number}_"
        if which == "I":
            need("MUX_FFI" not in item["enum"] or a("MUX_FFI") == "IBUF", f"{tile} {bel}: linked input registers")
            data, clock, enable = self.pad_input(tile, bel), "ICLK" + number, "ICE"
        else:
            source = "MUX_FFO" + number
            need(which == "T" or source not in item["enum"] or a(source) == "O" + number,
                 f"{tile} {bel}: linked output registers")
            data, clock, enable = self.input(tile, bel, which + number), "OTCLK" + number, which + "CE"
        need(not a((group if which == "I" else own) + "LATCH"), f"{tile} {bel}: latches in pads are not supported")
        enabled = "1"
        if which != "O" or "MUX_OCE" not in item["enum"] or a("MUX_OCE") == "OCE":
            enabled = self.input(tile, bel, enable)
        else:
            need(a("MUX_OCE") == "NONE", f"{tile} {bel}: the PCI clock enable is not supported")
        return "FF", {"D": data, "C": self.input(tile, bel, clock), "CE": enabled,
                      "SR": self.input(tile, bel, "SR") if a(group + "SR_ENABLE") else "0",
                      "REV": self.input(tile, bel, "REV") if a(group + "REV_ENABLE") else "0",
                      "=INIT": a((own if which == "I" else group) + "INIT"), "=SRVAL": a(own + "SRVAL"),
                      "=SYNC": a(group + "SR_SYNC"), "=LATCH": 0,
                      "=DELAY": a("IQ_DELAY_ENABLE") if which == "I" else 0}

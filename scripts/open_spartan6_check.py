# SPDX-License-Identifier: MPL-2.0
"""Rebuild the circuit from the bits of a finished image and compare it with the synthesized cells.

The image alone decides which pads, tables, registers, carry cells, clocks and wires exist. Every set
bit has to belong to one of them. Only then are the found cells compared with the netlist.
"""
from itertools import product

import open_spartan6_blocks as blocks
from open_spartan6_codec import DB, Chip, need, sources
from open_spartan6_route import Fabric, field

LETTERS = "ABCD"
HALF = (1 << 32) - 1
OUTPUTS = {"BRAM": blocks.data_pins("BRAM", "AB"), "DSP": blocks.data_pins("DSP", "P")}


def depends(table, j):
    """Whether a 64-entry table changes with input j."""
    low = sum(1 << a for a in range(64) if not a >> j & 1)
    return (table ^ table >> (1 << j)) & low != 0


class Image:
    """Lazy view of a decoded image. Signals are named after the cell output that drives them."""
    def __init__(self, tiles, part, chip=None, fabric=None):
        self.tiles, self.part = tiles, part
        self.chip = chip or Chip(part.split("-")[0])
        self.fabric = fabric or Fabric(self.chip)
        self.seen = self.chip.blank()
        for key, bits in self.seen.items():
            need(tiles.get(key, 0) & bits == bits, "missing default settings")
        self.traced, self.tables, self.regs, self.sums, self.clocks, self.exits = {}, {}, {}, {}, {}, {}
        self.pads, self.rams, self.products = {}, {}, {}
        self.sites = {"BRAM": set(blocks.sites(self.chip, "bram")), "DSP": set(blocks.sites(self.chip, "dsp"))}
        width, height = self.chip.width, self.chip.height
        base = dict(W=(0, self.chip.mid), E=(width-1, self.chip.mid), S=(self.chip.clk, 0), N=(self.chip.clk, height-1))
        self.lanes = {side: [(base[side][0]+dx, base[side][1]+dy, n, bits, code) for dx, dy, n, bits, code in lanes]
                      for side, lanes in DB["clocks"]["pads"].items()}

    def bits(self, key, bits):
        """Read a field and note that its bits are accounted for."""
        self.seen[key] = self.seen.get(key, 0) | sum(1 << (~b if b < 0 else b) for b in bits)
        return field(self.tiles.get(key, 0), bits)

    def attribute(self, key, kind, bel, name):
        bits, values = DB["bel"][kind][bel][1][name]
        value = self.bits(key, bits)
        if not values:
            return value
        found = [k for k, v in values.items() if v == value]
        need(found, f"invalid {bel}.{name} at {key}")
        return found[0]

    def source(self, x, y, wire):
        """Follow the switches from an input back to a cell output or a constant."""
        path, spot = [], (x, y, wire)
        while spot not in self.traced:
            need(spot not in path, f"routing loop at {spot}")
            path.append(spot)
            x, y, wire = spot
            if wire.startswith("OUT["):
                result = spot
                break
            muxes = self.fabric.muxes(x, y)
            need(wire in muxes, f"no driver for {spot}")
            bits, codes = muxes[wire]
            value = self.bits((x, y), bits)
            name = next((n for n, code in codes.items() if code == value), None)
            need(name, f"invalid switch at {spot}")
            if name in ("PULLUP", "TIE_1", "TIE_0"):
                result = "0" if name == "TIE_0" else "1"
                break
            need(name != "off" and not name.startswith("HCLK["), f"unrouted input {spot}")
            spot = self.fabric.origin(x, y, name)
            need(spot, f"open wire {name} at X{x}Y{y}")
        else:
            result = self.traced[spot]
        for step in path:
            self.traced[step] = result
        return result

    def pin(self, x, y, kind, bel, pin):
        return self.source(x, y, DB["bel"][kind][bel][0][pin])

    def table(self, x, y, n, j):
        """Table contents and the source of every input that matters."""
        key = x, y, n, j
        if key not in self.tables:
            kind, bel, a = self.chip.logic(x, y), f"SLICE[{n}]", LETTERS[j]
            need(kind, f"no logic at X{x}Y{y}")
            value = self.attribute((x, y), kind, bel, a + "6LUT")
            pins = ["1"]*6
            carry = f"MUX_{a}CY0" in DB["bel"][kind][bel][1] and \
                self.attribute((x, y), kind, bel, f"MUX_{a}CY0") == "O5"
            for i in range(6):
                if depends(value, i):
                    pins[i] = self.pin(x, y, kind, bel, f"{a}{i+1}")
                    # Only input 6 of a carry table is constant. It separates select and data.
                    need(isinstance(pins[i], tuple) != (carry and i == 5), f"table at X{x}Y{y} uses a constant input")
            self.tables[key] = value, pins
        return self.tables[key]

    def carry(self, x, y):
        """Selects and data of four positions, with the carry coming in from below or from the slice."""
        if (x, y) not in self.sums:
            kind, bel = self.chip.logic(x, y), "SLICE[0]"
            need(kind, "carry chain leaves the logic")
            below = self.attribute((x, y), kind, bel, "CYINIT") == "CIN"
            first = self.attribute((x, y), kind, bel, "PRECYINIT")
            need(not below or first == "CONST_0", "two carry inputs")
            if not below:
                first = self.pin(x, y, kind, bel, "AX") if first == "AX" else first[-1]
            for a in LETTERS:
                need(self.attribute((x, y), kind, bel, f"MUX_{a}CY0") == "O5", "carry data must come from the table")
                need(self.pin(x, y, kind, bel, a + "6") == "1", "carry table without both outputs")
            self.sums[x, y] = below, first, [self.table(x, y, 0, j) for j in range(4)]
            if below:
                self.carry(x, y-1)
        return self.sums[x, y]

    def register(self, x, y, n, j):
        key = x, y, n, j
        if key not in self.regs:
            kind, bel, a = self.chip.logic(x, y), f"SLICE[{n}]", LETTERS[j]

            def get(name):
                return self.attribute((x, y), kind, bel, name)

            need(get("FF_LATCH") == 0, "latch in the image")
            data = get("MUX_FF" + a)
            need(data in (a + "X", "O6", "XOR", "CY"), "unsupported register input")
            if data == a + "X":
                data = self.pin(x, y, kind, bel, a + "X")
            elif data == "O6":
                data = "table", self.table(x, y, n, j)
            else:
                self.carry(x, y)
                data = data, (x, y, j)
            ce = self.pin(x, y, kind, bel, "CE") if get("FF_CE_ENABLE") else "1"
            sr = self.pin(x, y, kind, bel, "SR") if get("FF_SR_ENABLE") else "0"
            sync = get("FF_SR_SYNC")
            need(sr != "0" or not sync, "unused reset mode")
            clock = self.clock(x, y, DB["bel"][kind][bel][0]["CLK"])
            self.regs[key] = dict(clock=clock, falling=get("CLK"), data=data, ce=ce, sr=sr, sync=sync,
                                  value=get(f"FF{a}_SRINIT"))
        return self.regs[key]

    def clock(self, x, y, wire):
        """Leaf, row and center buffers back to the clock pad."""
        bits, codes = self.fabric.muxes(x, y)[wire]
        value = self.bits((x, y), bits)
        name = next((n for n, code in codes.items() if code == value), "")
        need(name.startswith("HCLK["), f"no global clock at {wire} of X{x}Y{y}")
        line, region = int(name[5:-1]), y//16
        leaf = DB["clocks"]["leaves"]["S" if y % 16 < 8 else "N"][line]
        need(self.bits(("H", x, region), [leaf]), "leaf clock is off")
        bits, code = DB["clocks"]["rows"]["W" if x <= self.chip.clk else "E"][line]
        need(self.bits(("S", 16*region+7), bits) == code, "row clock is off")
        if line not in self.clocks:
            lane = DB["clocks"]["buffers"][line]
            bits, codes = DB["clocks"]["muxes"][lane]
            value = self.bits((self.chip.clk, self.chip.mid), bits)
            side = next((s for s, code in codes.items() if code == value), None)
            need(side, "center clock buffer without a source")
            px, py, n, bits, code = self.lanes[side][lane % 8]
            need(self.bits(("K", side), bits) == code, "clock pad is not connected")
            self.clocks[line] = px, py, n
        return self.clocks[line]

    def settings(self, kind, side, x, y):
        """All settings of a block or of one half of it."""
        result = {}
        for name, (field_bits, values) in DB["blocks"][kind][side][1].items():
            value = 0
            for row, bit in field_bits:
                value = 2*value + self.bits((x, y+row), [bit])
            result[name] = next((k for k, v in values.items() if v == value), None) if values else value
        return result

    def block_pin(self, kind, x, y, name):
        row, wire = blocks.pin(kind, name)
        return self.source(x, y+row, wire)

    def ram(self, x, y):
        """A block RAM: width, write mode and signals of both ports, and the contents."""
        if (x, y) not in self.rams:
            need((x, y) in self.sites["BRAM"], f"no block RAM at X{x}Y{y}")
            halves = [self.settings("BRAM", side, x, y) for side in (0, 1)]
            ports = {p: (int(halves[0]["DATA_WIDTH_" + p]), halves[0]["WRITE_MODE_" + p]) for p in "AB"
                     if halves[0]["DATA_WIDTH_" + p] not in (None, "0")}
            need(ports, f"block RAM at X{x}Y{y} has no port")
            for name, value in blocks.settings(ports, self.chip.model.endswith("L")).items():
                need(all(h.get(name) == value for h in halves), f"block RAM setting {name} at X{x}Y{y}")
            need(all(len(h) == len(blocks.settings(ports, False)) for h in halves), "block RAM settings")
            found = {}

            def pins(*names):
                return [self.block_pin("BRAM", x, y, name) for name in names]

            for p in "AB":
                need(pins("RST" + p) == ["0"], f"block RAM reset at X{x}Y{y}")
                enable, = pins("EN" + p)
                if p not in ports:
                    need(enable == "0", f"unused port of the block RAM at X{x}Y{y} is on")
                    continue
                width, mode = ports[p]
                row, wire = blocks.pin("BRAM", "CLK" + p)
                clock = self.clock(x, y+row, wire)
                write = pins(*(f"WE{p}[{j}]" for j in range(4)))
                lanes = max(1, width//9)
                need(write == write[:lanes]*(4//lanes), f"write enables of the block RAM at X{x}Y{y}")
                found[p] = dict(width=width, mode=mode, clock=clock, enable=enable, write=write,
                                address=pins(*(f"ADDR{p}[{j}]" for j in range(blocks.address(width), 14))),
                                data=pins(*(blocks.lane(p, "DI", j) for j in range(width))))
            need(len({p["clock"] for p in found.values()}) == 1 or
                 all(p["mode"] == "WRITE_FIRST" for p in found.values()), "READ_FIRST with two clocks")
            wide = any(width == 36 for width, _ in ports.values())
            data = self.tiles.get(("B", x, y))
            self.rams[x, y] = found, blocks.unpack_contents(data, wide) if data else 0
        return self.rams[x, y]

    def multiplier(self, x, y):
        """Both operands of a multiplier without registers."""
        if (x, y) not in self.products:
            need((x, y) in self.sites["DSP"], f"no multiplier at X{x}Y{y}")
            for name, value in self.settings("DSP", 0, x, y).items():
                need(blocks.PRODUCT_SETTINGS[name] == value, f"multiplier setting {name} at X{x}Y{y}")
            for name, level in blocks.PRODUCT_TIES.items():
                need(self.block_pin("DSP", x, y, name) == level, f"multiplier input {name} at X{x}Y{y}")
            self.products[x, y] = [[self.block_pin("DSP", x, y, f"{side}[{j}]") for j in range(18)] for side in "AB"]
        return self.products[x, y]

    def output(self, spot):
        """What drives a cell output, as (kind, position).

        The kinds are table, register, sum, carry, pad, ram and multiplier.
        """
        if spot not in self.exits:
            x, y, wire = spot
            kind = self.chip.logic(x, y)
            index = int(wire[4:-1])
            if kind:
                n, j, pin = 1 - index//12, index % 12//3, index % 3
                a, bel = LETTERS[j], f"SLICE[{n}]"
                need(DB["bel"][kind][bel][0][a + ("", "MUX", "Q")[pin]] == wire, "output table")
                if pin == 0:
                    self.table(x, y, n, j)
                    found = "table", (x, y, n, j)
                elif pin == 2:
                    self.register(x, y, n, j)
                    found = "register", (x, y, n, j)
                else:
                    mode = self.attribute((x, y), kind, bel, f"MUX_{a}OUT")
                    need(n == 0 and mode in ("XOR", "CY"), "unsupported slice output")
                    self.carry(x, y)
                    found = "sum" if mode == "XOR" else "carry", (x, y, j)
            elif (block := next((k for k, s in self.sites.items() if (x, y - y%4) in s), None)):
                need((y%4, wire) in OUTPUTS[block], f"unsupported output {spot}")
                side, j = OUTPUTS[block][y%4, wire]
                if block == "BRAM":
                    ports, _ = self.ram(x, y - y%4)
                    need(side in ports and j < ports[side]["width"], f"unused output {spot}")
                    found = "ram", (x, y - y%4, side, j)
                else:
                    self.multiplier(x, y - y%4)
                    found = "multiplier", (x, y - y%4, j)
            else:
                need((x, y) in self.chip.pads and index in (0, 7), f"no cell drives {spot}")
                found = "pad", (x, y, int(index == 0))
            self.exits[spot] = found
        return self.exits[spot]

    def pad(self, x, y, n):
        """Settings of one pad, or None if it is unused."""
        key, bel = ("I", x, y), f"IOB[{n}]"
        if not self.tiles.get(key, 0) >> 64*n & (1 << 64) - 1:
            return None
        found = {name: self.attribute(key, "IOB", bel, name) for name in DB["bel"]["IOB"][bel][1]}
        kind = "IOI_WE" if x in (0, self.chip.width-1) else "IOI_SN"

        def get(bel, name):
            return self.attribute((x, y), kind, f"{bel}[{n}]", name)

        need(found["PULL"] == "NONE" and found["SUSPEND"] == "_3STATE" and found["PSLEW"] == found["NSLEW"] == 4,
             "unexpected pad mode")
        used = {"PULL", "SUSPEND", "PSLEW", "NSLEW", "PDRIVE", "NDRIVE", "OUTPUT_ENABLE", "IBUF_MODE", "DIFF_MODE"}
        need(not any(v for k, v in found.items() if k not in used) and found.get("DIFF_MODE", "NONE") == "NONE",
             "unexpected pad settings")
        need(found["IBUF_MODE"] in ("NONE", "CMOS_VCCAUX"), "input mode")
        result = dict(input=found["IBUF_MODE"] != "NONE", output=bool(found["OUTPUT_ENABLE"]),
                      drive=(found["PDRIVE"], found["NDRIVE"]), fabric=bool(get("ILOGIC", "ENABLE")))
        need(result["input"] or result["output"], "pad without a buffer")
        need(result["fabric"] != bool(get("ILOGIC", "I_DELAY_ENABLE")), "input delay")
        if result["output"]:
            need(get("OLOGIC", "ENABLE") and get("OLOGIC", "FFO_RANK1_BYPASS") and get("OLOGIC", "MUX_O") == "D1",
                 "pad output path")
            result["data"] = self.pin(x, y, kind, f"OLOGIC[{n}]", "D1")
            tri = get("OLOGIC", "MUX_T") == "T1"
            need(tri == bool(get("OLOGIC", "FFT_RANK1_BYPASS")), "pad enable path")
            result["release"] = self.pin(x, y, kind, f"OLOGIC[{n}]", "T1") if tri else "0"
        return result

    def walk(self):
        """Decode everything that the pads and registers depend on."""
        names = {tuple(spot): ball for ball, spot in sources(self.part).items()}
        for key in self.tiles:
            if key[0] == "I":
                for n in (0, 1):
                    if found := self.pad(*key[1:], n):
                        need((*key[1:], n) in names, "an unbonded pad is in use")
                        self.pads[names[(*key[1:], n)]] = found
        done, todo = set(), [v for p in self.pads.values() for v in (p.get("data"), p.get("release"))]
        while todo:
            spot = todo.pop()
            if not isinstance(spot, tuple) or spot in done:
                continue
            done.add(spot)
            kind, where = self.output(spot)
            todo += self.inputs(kind, where)
        return done

    def inputs(self, kind, where):
        if kind == "table":
            return self.table(*where)[1]
        if kind == "register":
            reg = self.regs[where]
            nets = [reg["ce"], reg["sr"]]
            if reg["data"][0] == "table":
                return nets + reg["data"][1][1]
            if reg["data"][0] in ("XOR", "CY"):
                return nets + self.inputs("sum", reg["data"][1])
            return nets + [reg["data"]]
        if kind in ("sum", "carry"):
            x, y, _ = where
            nets = []
            while True:
                below, first, rows = self.carry(x, y)
                nets += [n for _, pins in rows for n in pins] + ([] if below else [first])
                if not below:
                    return nets
                y -= 1
        if kind == "ram":
            return [n for p in self.ram(*where[:2])[0].values() for n in
                    [p["enable"], *p["write"], *p["address"], *p["data"]]]
        if kind == "multiplier":
            return sum(self.multiplier(*where[:2]), [])
        return []

    def unexplained(self):
        return [key for key, value in self.tiles.items()
                if (key[1:] not in self.rams if key[0] == "B" else value & ~self.seen.get(key, 0))]

    def verilog(self, names):
        """Simulation model of the image. names gives the port expression of each ball."""
        balls = {tuple(spot): ball for ball, spot in sources(self.part).items()}
        lines, regs = [], []

        def net(spot):
            if isinstance(spot, str):
                return "1'b" + spot
            kind, where = self.output(spot)
            if kind == "pad":
                return names[balls[where]]
            return signal(kind, where)

        def signal(kind, where):
            if kind in ("sum", "carry", "multiplier"):
                x, y, j = where
                return f"{kind}_{x}_{y}[{j}]"
            if kind == "ram":
                return "ram_{}_{}_{}[{}]".format(*where)
            return kind[0] + "_" + "_".join(map(str, where))

        def lookup(table, half=None):
            value, pins = table
            if half is None and pins[5] == "1":
                half = 1
            if half is not None:
                value = (value >> 32*half & HALF) * (1 << 32 | 1)
            # The lower half of a carry table can read the output of the upper half. Leave out what does not matter.
            index = ", ".join(net(p) if depends(value, j) else "1'b1" for j, p in reversed(list(enumerate(pins))))
            return f"1'(64'h{value:016x} >> {{{index}}})"

        for where, table in sorted(self.tables.items()):
            lines.append(f"wire {signal('table', where)} = {lookup(table)};")
        for (x, y), (below, first, rows) in sorted(self.sums.items()):
            start = f"carry_{x}_{y-1}[3]" if below else net(first)
            lines += [f"wire [3:0] sum_{x}_{y}, carry_{x}_{y};",
                      f"wire [3:0] pick_{x}_{y} = {{{', '.join(lookup(t) for t in reversed(rows))}}};",
                      f"wire [3:0] data_{x}_{y} = {{{', '.join(lookup(t, 0) for t in reversed(rows))}}};",
                      f"assign sum_{x}_{y} = pick_{x}_{y} ^ {{carry_{x}_{y}[2:0], {start}}};",
                      f"assign carry_{x}_{y} = pick_{x}_{y} & {{carry_{x}_{y}[2:0], {start}}} | "
                      f"~pick_{x}_{y} & data_{x}_{y};"]
        for where, reg in sorted(self.regs.items()):
            q, data = signal("register", where), reg["data"]
            if data[0] == "table":
                data = signal("table", where)
            elif data[0] in ("XOR", "CY"):
                data = signal("sum" if data[0] == "XOR" else "carry", data[1])
            else:
                data = net(data)
            clock = names[balls[reg["clock"]]]
            edge = "negedge" if reg["falling"] else "posedge"
            reset, extra = net(reg["sr"]), ""
            if not reg["sync"] and reg["sr"] != "0":
                lines.append(f"wire {q}_reset = {reset};")
                reset, extra = f"{q}_reset", f" or posedge {q}_reset"
            regs.append(f"reg {q} = 1'b{reg['value']};")
            lines.append(f"always @({edge} {clock}{extra}) if ({reset}) {q} <= 1'b{reg['value']}; "
                         f"else if ({net(reg['ce'])}) {q} <= {data};")
        def bus(spots):
            return "{" + ", ".join(net(s) for s in reversed(spots)) + "}"

        for (x, y), (a, b) in sorted(self.products.items()):
            lines.append(f"wire signed [35:0] multiplier_{x}_{y} = $signed({bus(a)}) * $signed({bus(b)});")
        for (x, y), (ports, contents) in sorted(self.rams.items()):
            name = f"ram_{x}_{y}"
            regs.append(f"reg [{blocks.SIZE-1}:0] {name} = {blocks.SIZE}'h{contents:x};")
            runs = {}
            for p, port in ports.items():
                clock, low = names[balls[port["clock"]]], 14 - len(port["address"])
                at = bus(["0"]*low + port["address"])
                regs.append(f"reg [{port['width']-1}:0] {name}_{p} = 0;")
                lines += [f"wire [13:0] {name}_{p}_at = {at};",
                          # Bytes have nine bits. Ports of less than nine use the lower eight.
                          f"wire [14:0] {name}_{p}_low = {name}_{p}_at[13:3] * 9 + {name}_{p}_at[2:0];",
                          f"wire [{port['width']-1}:0] {name}_{p}_in = {bus(port['data'])};",
                          f"wire [3:0] {name}_{p}_we = {net(port['enable'])} ? {bus(port['write'])} : 4'b0;"]
                runs.setdefault(clock, []).append(p)
            for clock, group in runs.items():
                lines.append(f"always @(posedge {clock}) begin : {name}_{''.join(group)}_run")
                lines.append("integer j, k; reg old, hit;")
                for p in group:
                    port, me = ports[p], f"{name}_{p}"
                    lines += [f"for (j = 0; j < {port['width']}; j = j + 1) if ({net(port['enable'])}) begin",
                              f"k = {me}_low + j; old = {name}[k]; hit = 0;"]
                    for q in group:
                        if q != p:
                            you, width = f"{name}_{q}", ports[q]["width"]
                            lines += [f"if (k >= {you}_low && k < {you}_low + {width})",
                                      f"hit = {you}_we[(k - {you}_low) / 9];"]
                            if ports[q]["mode"] != "READ_FIRST":
                                # The other port writes this bit now. What a read returns is undefined.
                                lines.append("if (hit) old = 1'bx;")
                    new = f"{me}_we[j/9] ? {me}_in[j] : " if port["mode"] == "WRITE_FIRST" else ""
                    lines += [f"if ({me}_we[j/9]) {name}[k] <= hit ? 1'bx : {me}_in[j];",
                              f"{me}[j] <= {new}old; end"]
                lines.append("end")
        for ball, pad in sorted(self.pads.items()):
            if pad["output"]:
                value = net(pad["data"])
                if pad["release"] != "0":
                    value = f"{net(pad['release'])} ? 1'bz : {value}"
                lines.append(f"assign {names[ball]} = {value};")
        return regs + lines


def same_table(value, pins, expected):
    """Compare a physical table with a function of nets over every input combination."""
    nets, function = expected
    signals = sorted({s for s in [*pins, *nets] if isinstance(s, int)})
    for levels in product((0, 1), repeat=len(signals)):
        level = {"0": 0, "1": 1, **dict(zip(signals, levels))}
        index = sum(level[s] << j for j, s in enumerate(pins))
        if value >> index & 1 != function([level[n] for n in nets]):
            return False
    return True


def lut_function(p, init):
    nets = [p[f"I{j}"] for j in range(len(p) - 1)]
    return nets, lambda levels: init >> sum(v << j for j, v in enumerate(levels)) & 1


def readback(design, tiles, part):
    """Check a decoded image against the netlist and return its simulation model."""
    image = Image(tiles, part, design.chip, design.fabric)
    image.walk()
    owner = {spot: net for net, spot in design.drivers.items()}
    luts = {at: design.items[i][1]["O"] for i, at in design.pos.items() if design.items[i][0].startswith("LUT")}
    sums = {at: design.items[i][1] for i, at in design.pos.items() if design.items[i][0] == "CARRY4"}

    def net(spot):
        if isinstance(spot, str):
            return spot
        need(spot in owner, f"unknown signal at {spot}")
        return owner[spot]

    def table(where, expected, half=None):
        value, spots = image.table(*where)
        pins = [net(s) for s in spots]
        if half == 0:
            value, pins = (value & HALF) * (1 << 32 | 1), pins[:5] + ["1"]
        need(same_table(value, pins, expected), f"wrong table at {where}")

    def buffer(value):
        return ["0" if value == "x" else value], lambda levels: levels[0]

    found = set()
    for i, (k, p, init) in enumerate(design.items):
        if k in ("IBUF", "OBUF", "OBUFT", "IOBUF"):
            ball = design.pins[design.labels[p[dict(IBUF="I", IOBUF="IO").get(k, "O")]]]
            pad = image.pads.get(ball)
            need(pad, f"pad {ball} is off")
            found.add(ball)
            clock = k == "IBUF" and p["O"] in design.clocks.inputs
            need((pad["input"], pad["output"], pad["fabric"]) ==
                 (k in ("IBUF", "IOBUF"), k != "IBUF", k in ("IBUF", "IOBUF") and not clock), f"wrong mode of {ball}")
            levels = (design.levels["PDRIVE"], design.levels["NDRIVE_2V5"])
            need(pad["drive"] == (levels if k != "IBUF" else (0, 0)), f"wrong drive of {ball}")
            if k != "IBUF":
                need(net(pad["data"]) == p["I"] and net(pad["release"]) == p.get("T", "0"), f"wrong signal on {ball}")
            if pad["fabric"]:
                x, y, n = design.pads[ball]
                need(design.drivers[p["O"]] == (x, y, f"OUT[{0 if n else 7}]"), f"wrong input of {ball}")
        elif k == "BUFG":
            line = design.clocks.outputs[p["O"]]
            if line in image.clocks:
                need(image.clocks[line] == tuple(design.pads[design.clocks.inputs[p["I"]]]), "wrong clock pad")
        elif k.startswith("LUT"):
            x, y, n, j = design.pos[i]
            table((x, y, n, j), lut_function(p, init))
            need(image.output(design.drivers[p["O"]]) == ("table", (x, y, n, j)), "wrong table output")
        elif k.startswith("FD"):
            where = design.pos[i]
            reg = image.register(*where)
            kind = k.removesuffix("_1")
            sr = p[dict(FDRE="R", FDSE="S", FDCE="CLR", FDPE="PRE")[kind]]
            need((reg["falling"], net(reg["ce"]), net(reg["sr"]), reg["value"]) == (k != kind, p["CE"], sr, init)
                 and (sr == "0" or reg["sync"] == (kind in ("FDRE", "FDSE"))), f"wrong register at {where}")
            need(image.clocks[design.clocks.outputs[p["C"]]] == reg["clock"], "wrong register clock")
            data = reg["data"]
            if data[0] == "table":
                x, y, n, j = where
                need(owner.get((x, y, f"OUT[{12*(1-n)+3*j}]")) == p["D"], "wrong table before a register")
            elif data[0] in ("XOR", "CY"):
                x, y, j = data[1]
                need(sums[x, y, 0]["O" if data[0] == "XOR" else "CO"][j] == p["D"], "wrong sum before a register")
            else:
                need(net(data) == p["D"], "wrong register data")
            need(image.output(design.drivers[p["Q"]]) == ("register", where), "wrong register output")
        elif k == blocks.MEMORY:
            x, y = design.blocks[i]
            ports, contents = image.ram(x, y)
            need({p: (port["width"], port["mode"]) for p, port in ports.items()} == init["ports"],
                 f"wrong ports of the block RAM at X{x}Y{y}")
            need(contents == init["contents"], f"wrong contents of the block RAM at X{x}Y{y}")
            for side, port in ports.items():
                width = port["width"]
                wanted = [p["EN" + side], *p["WE" + side], *p["ADDR" + side][blocks.address(width):],
                          *p["DI" + side][:width]]
                need([net(s) for s in [port["enable"], *port["write"], *port["address"], *port["data"]]] ==
                     ["1" if n == "x" else n for n in wanted],
                     f"wrong signal at port {side} of the block RAM at X{x}Y{y}")
                need(image.clocks[design.clocks.outputs[p["CLK" + side]]] == port["clock"], "wrong block RAM clock")
                for j, n in enumerate(p["DO" + side][:width]):
                    need(image.output(design.drivers[n]) == ("ram", (x, y, side, j)), "wrong block RAM output")
        elif k == blocks.PRODUCT:
            x, y = design.blocks[i]
            need([[net(s) for s in side] for side in image.multiplier(x, y)] ==
                 [["1" if n == "x" else n for n in p[side]] for side in "AB"], f"wrong operand at X{x}Y{y}")
            for j, n in enumerate(p["P"]):
                need(image.output(design.drivers[n]) == ("multiplier", (x, y, j)), "wrong multiplier output")
        else:
            x, y, _ = design.pos[i]
            below, first, _ = image.carry(x, y)
            if below:
                need(sums[x, y-1, 0]["CO"][3] == p["CI"], "wrong carry cascade")
            else:
                need(p["CI"] == "0" and net(first) == p["CYINIT"], "wrong carry input")
            for j in range(4):
                table((x, y, 0, j), buffer(p["DI"][j]), 0)
                if (x, y, 0, j) in luts:
                    need(luts[x, y, 0, j] == p["S"][j], "wrong carry select")
                else:
                    table((x, y, 0, j), buffer(p["S"][j]))
                for pin, kind in (("O", "sum"), ("CO", "carry")):
                    spot = design.drivers.get(p[pin][j])
                    need(spot is None or image.output(spot) == (kind, (x, y, j)), "wrong carry output")
    need(found == set(image.pads), "unexpected pads in use")
    need(not image.unexplained(), f"unexplained bits in {image.unexplained()[:4]}")
    # Different settings can mean the same, such as a tied and a pulled-up input. Expect the written one.
    for (key, bel, name), (bits, value) in design.settings.items():
        need(field(tiles.get(key, 0), bits) == value, f"{bel}.{name} at {key} differs from the design")
    return image


def model(design, image):
    """Verilog module with the ports of the source and the logic of the image."""
    declared = []
    for name, port in design.module["ports"].items():
        count, low = len(port["bits"]), port.get("offset", 0)
        high = low + count - 1
        high, low = (low, high) if port.get("upto") else (high, low)
        declared.append(port["direction"] + (f" [{high}:{low}] " if count > 1 else " ") + name)
    names = {ball: label for label, ball in design.pins.items()}
    return "\n".join(["module chip(" + ", ".join(declared) + ");", *image.verilog(names), "endmodule", ""])

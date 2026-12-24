#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Virtex-4 designs. The packet code and slice architecture differ from Virtex-5."""
from collections import defaultdict

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex5 import cells, ports, main, IO, FF, Clocks, sites
from open_virtex5_check import table_check, wire
from open_virtex5_route import field, write, route, trace, fabric
from open_virtex4_codec import PART, encode, decode, need, blank, DB

MUX = DB["mux"]
PASS = {w: (dx, dy, s) for d, dx, dy in (("W", -1, 0), ("E", 1, 0), ("S", 0, -1), ("N", 0, 1))
        for w, s in DB["links"][d].items()}


def origin(x, y, w, bounds=None):
    while w in PASS:
        if w.startswith(("LH[", "LV[")):
            return None
        dx, dy, w = PASS[w]
        x, y = x + dx, y + dy
        if bounds is not None and not bounds(x, y):
            return None
    return x, y, w


def graph():
    edges = defaultdict(list)
    for target, (_, opts) in MUX.items():
        if target.startswith(("LH", "LV", "IMUX_CLK", "IMUX_BOUNCE")):
            continue
        for w, value in opts.items():
            p = origin(17, 48, w)
            if not value or not p:
                continue
            x, y, source = p
            if source.startswith(("OUT_BEST[", "OUT_SEC[", "OUT_HALF0[", "DBL_", "HEX_", "OMUX[")):
                if source in MUX or source.startswith("OUT_"):
                    edges[source].append((17-x, 48-y, target, w))
    return edges


EDGES = graph()


def node(xy, b, pin):
    name = DB["bel"][b][0][pin]
    return (*xy, DB["inv"][name][0] if name in DB["inv"] else name)


class Design:
    def __init__(self, module, pinmap, part=PART, standard="LVCMOS25"):
        self.chip = DB["chips"][part.split("-")[0]]
        self.graph = fabric(self.chip, EDGES, origin)
        self.drive_codes = DB["drive"][standard]
        self.pads = DB["packages"][part]
        self.module, self.pins, self.items = module, pinmap, cells(module)
        self.labels = ports(module)
        need(set(self.labels.values()) == set(pinmap) and pinmap, "PCF must cover every port exactly")
        self.drivers, self.loads, self.settings = {}, defaultdict(list), {}
        self.fixed, self.pos = {}, {}
        locations = sites(self.chip, self.graph[4], 4, len(self.items) > 220)[0]
        # Slices 0 and 2 share the measured FFX and FF_SR_ENABLE field layout.
        slots = ((xy, f"clb.SLICE[{j}]") for j in (0, 2) for xy in locations)
        self.slices = {}
        self.clocks = Clocks(self, DB, 4)
        from open_virtex5_blocks import place_blocks
        place_blocks(self, DB)
        seen = set()
        for i, (k, p, init) in enumerate(self.items):
            if k in IO:
                pad = p["IO" if k == "IOBUF" else "I" if k == "IBUF" else "O"]
                need(pad in self.labels and pad not in seen, "bad pad connection")
                seen.add(pad)
                self.pad(k, p, pinmap[self.labels[pad]])
            elif k not in ("BUFG", "LR_VRAM", "LR_VPRODUCT"):
                xy, bel = next(slots, (None, None))
                self.pos[i], self.slices[i] = xy, bel
                need(xy, "placement full")
                if k in FF:
                    self.register(xy, bel, k, p, init)
                else:
                    need(k in ("LUT1", "LUT2", "LUT3", "LUT4"), f"unsupported Virtex-4 cell {k}")
                    n = int(k[-1])
                    for j in range(n):
                        self.load(p[f"I{j}"], xy, bel, f"F{j+1}")
                    self.set(xy, bel, "F", sum(init << j for j in range(0, 16, 1 << n)))
                    self.drive(p["O"], xy, bel, "X")
        need(seen == set(self.labels), "port without pad")
        need(not self.clocks.inputs.intersection(self.loads), "BUFG input must be dedicated")
        if "0" in self.loads:
            xy, bel = next(slots, (None, None))
            need(xy, "no free constant site")
            self.drive("0", xy, bel, "X")
            self.set(xy, bel, "F", 0)

    def set(self, xy, b, name, value):
        bits, opts = DB["bel"][b][1][name]
        self.settings[xy, b, name] = bits, opts[value] if opts else value

    def drive(self, net, xy, b, pin):
        need(net not in self.drivers, "multiple drivers")
        self.drivers[net] = node(xy, b, pin)

    def load(self, net, xy, b, pin):
        p = node(xy, b, pin)
        if net == "1":
            need(MUX[p[2]][1].get("PULLUP") == 0, "missing pullup")
        else:
            need(net != "x", "undefined signal")
            self.loads[net].append(p)

    def pad(self, k, p, ball):
        x, y, i = self.pads[ball]
        xy = x, y
        b, il, ol = f"io.IOB[{i}]", f"io.ILOGIC[{i}]", f"io.OLOGIC[{i}]"
        self.set(xy, b, "PULL", "NONE")
        if k in ("IBUF", "IOBUF"):
            self.set(xy, b, "IBUF_MODE", "CMOS")
            self.set(xy, il, "FFI_ENABLE", 1)
            self.set(xy, il, "DDR_CLK_EDGE", "SAME_EDGE")
            self.set(xy, il, "IOBDELAY_VALUE_CUR", 0)
            if p["O"] in self.clocks.inputs:
                need(k == "IBUF", "clock pad must be input only")
            else:
                self.drive(p["O"], xy, il, "O")
        for key in ("PDRIVE", "NDRIVE"):
            self.set(xy, b, "V4_" + key, 0 if k == "IBUF" else self.drive_codes[key])
        if k != "IBUF":
            self.set(xy, b, "OUTPUT_ENABLE", 3)
            for a in ("PSLEW", "NSLEW", "OUTPUT_MISC"):
                self.set(xy, b, "V4_" + a, self.drive_codes[a if a == "OUTPUT_MISC" else a + "_SLOW"])
            self.set(xy, ol, "V4_MUX_O", "D1")
            self.set(xy, ol, "V4_MUX_T", "T1")
            self.set(xy, ol, "INIT_LOADCNT", 0)
            self.set(xy, ol, "D1", 0)
            self.load(p["I"], xy, ol, "D1")
            t = p.get("T", "0")
            self.set(xy, ol, "T1", int(t == "0"))
            self.load("1" if t == "0" else t, xy, ol, "T1")

    def register(self, xy, bel, k, p, init):
        hclk = self.clocks.register(xy, p["C"])
        falling = k.endswith("_1")
        k = k.removesuffix("_1")
        self.drive(p["Q"], xy, bel, "XQ")
        self.load(p["D"], xy, bel, "BX")
        for name, value in (("DXMUX", "BX"), ("BX", 0), ("FFX_INIT", init),
                            ("FFX_SRVAL", int(k in ("FDSE", "FDPE"))),
                            ("FF_SR_SYNC", int(k in ("FDSE", "FDRE"))), ("FF_SR_ENABLE", 1)):
            self.set(xy, bel, name, value)
        for key, signal in (("CE", p["CE"]), ("SR", p[FF[k]]), ("CLK", hclk)):
            inv = DB["bel"][bel][0][key]
            w, bits = DB["inv"][inv]
            self.settings[xy, "INT", inv] = bits, int(falling if key == "CLK" else signal == "0")
            if signal in ("0", "1", hclk):
                bits, opts = MUX[w]
                self.settings[xy, "INT", w] = bits, opts[hclk if key == "CLK" else "TIE_1"]
            else:
                self.load(signal, xy, bel, key)

    def configured(self):
        tiles = blank(self.chip)
        tiles.update(self.fixed)
        for (xy, _, _), (bits, value) in self.settings.items():
            write(tiles, xy, bits, value)
        return tiles

    def build(self):
        tiles = self.configured()
        self.switches = route(self.drivers, self.loads, tiles, MUX, self.graph)
        return tiles

    def check(self, tiles):
        for (xy, b, a), (bits, value) in self.settings.items():
            need(field(tiles.get(xy, 0), bits) == value, f"incorrect {b}.{a} at {xy}")
        return trace(tiles, self.drivers, self.loads, self.configured(), MUX, self.graph[1])


def readback(design, tiles):
    """Compare the selected pad modes, FF controls and all LUT rows to Yosys."""
    actual = design.check(tiles)
    decl, lines, nets, regs = [], [], set(), set()
    for name, port in design.module["ports"].items():
        count = len(port["bits"])
        lo = port.get("offset", 0)
        hi = lo + count - 1
        if port.get("upto"):
            hi, lo = lo, hi
        decl.append(port["direction"] + (f" [{hi}:{lo}] " if count > 1 else " ") + name)

    def get(b, key):
        bits, opts = DB["bel"][b][1][key]
        code = field(tiles.get(xy, 0), bits)
        return next((name for name, val in opts.items() if val == code), code)

    def src(b, pin):
        p = node(xy, b, pin)
        bits, opts = MUX[p[2]]
        value = field(tiles.get(xy, 0), bits)
        if value in (opts.get("TIE_1"), opts.get("PULLUP")):
            return "1"
        need(p in actual, "missing terminal")
        return actual[p]

    def control(key):
        source = src(bel, key)
        inv = DB["bel"][bel][0][key]
        if field(tiles[xy], DB["inv"][inv][1]):
            need(source == "1", "inverted FF control")
            return "0"
        return source

    for i, cell in enumerate(design.module["cells"].values()):
        kind = cell["type"]
        if kind in ("LR_VRAM", "LR_VPRODUCT"):
            for values in cell["connections"].values():
                nets.update(n for n in values if isinstance(n, int))
            lines.extend(design.blocks[i].model(i, tiles, actual, wire))
            continue
        p = {n: v[0] for n, v in cell["connections"].items()}
        nets.update(n for n in p.values() if isinstance(n, int))
        init = int(cell.get("parameters", {}).get("INIT", "0").replace("x", "0"), 2)
        if kind in IO:
            port = design.labels[p["IO" if kind == "IOBUF" else "I" if kind == "IBUF" else "O"]]
            x, y, n = design.pads[design.pins[port]]
            xy, b = (x, y), f"io.IOB[{n}]"
            need(get(b, "PULL") == "NONE", "pad pull")
            if kind in ("IBUF", "IOBUF"):
                need(get(b, "IBUF_MODE") == "CMOS", "CMOS input")
                if p["O"] not in design.clocks.inputs:
                    need(design.drivers[p["O"]] == node(xy, f"io.ILOGIC[{n}]", "O"), "input wire")
                lines.append(f"assign {wire(p['O'])} = {port};")
            if kind != "IBUF":
                need(get(b, "OUTPUT_ENABLE") == 3 and [get(b, "V4_" + a) for a in
                     ("PDRIVE", "NDRIVE", "PSLEW", "NSLEW", "OUTPUT_MISC")] ==
                     [design.drive_codes[a] for a in ("PDRIVE", "NDRIVE", "PSLEW_SLOW", "NSLEW_SLOW", "OUTPUT_MISC")],
                     "expected CMOS 12 mA slow")
                o = f"io.OLOGIC[{n}]"
                need(get(o, "V4_MUX_O") == "D1" and get(o, "V4_MUX_T") == "T1" and not get(o, "D1"),
                     "OLOGIC mux")
                data, t, inv = src(o, "D1"), src(o, "T1"), get(o, "T1")
                need(data == p["I"] and (t if not inv else "0" if t == "1" else None) == p.get("T", "0"),
                     "incorrect pad controls")
                lines.append(f"assign {port} = ({wire(t)} ^ 1'b{inv}) ? 1'bz : {wire(data)};")
        elif kind == "BUFG":
            need(p["I"] in design.clocks.inputs and p["O"] in design.clocks.outputs, "BUFG")
            lines.append(f"assign {wire(p['O'])} = {wire(p['I'])};")
        elif kind.startswith("LUT") or kind == "INV":
            xy, bel = design.pos[i], design.slices[i]
            lut = get(bel, "F")
            ins = [src(bel, f"F{j}") for j in range(1, 5)]
            ref = [p["I"]] if kind == "INV" else [p[f"I{j}"] for j in range(int(kind[-1]))]
            table_check(lut, ins, ref, 1 if kind == "INV" else init)
            need(design.drivers[p["O"]] == node(xy, bel, "X"), "LUT output")
            index = "{" + ",".join(map(wire, reversed(ins))) + "}"
            lines.append(f"assign {wire(p['O'])} = (16'h{lut:04x} >> {index});")
        elif kind in FF:
            xy, bel = design.pos[i], design.slices[i]
            clk, inv_bits = DB["inv"][DB["bel"][bel][0]["CLK"]]
            bits, opts = MUX[clk]
            h = design.clocks.outputs[p["C"]][1]
            inv = field(tiles[xy], inv_bits)
            need(field(tiles[xy], bits) == opts[f"HCLK[{h}]"] and inv == kind.endswith("_1"), "clock path")
            edge = "negedge" if inv else "posedge"
            kind = kind.removesuffix("_1")
            need(get(bel, "DXMUX") == "BX" and not get(bel, "BX") and get(bel, "FF_SR_ENABLE")
                 and not get(bel, "FF_LATCH") and design.drivers[p["Q"]] == node(xy, bel, "XQ"), "FF mode")
            d, ce, sr = src(bel, "BX"), control("CE"), control("SR")
            start, reset, sync = [get(bel, k) for k in ("FFX_INIT", "FFX_SRVAL", "FF_SR_SYNC")]
            need((d, ce, sr, start, reset, sync) == (p["D"], p["CE"], p[FF[kind]], init,
                 kind in ("FDPE", "FDSE"), kind in ("FDRE", "FDSE")), "FF function")
            q = wire(p["Q"])
            regs.add(p["Q"])
            extra = f" or posedge {wire(sr)}" if not sync and sr != "0" else ""
            lines += [f"initial {q} = 1'b{start};", f"always @({edge} {wire(p['C'])}{extra}) "
                      f"if ({wire(sr)}) {q} <= 1'b{reset}; else if ({wire(ce)}) {q} <= {wire(d)};"]
        else:
            raise ValueError(f"unhandled primitive {kind}")
    declarations = [("reg " if n in regs else "wire ") + wire(n) + ";" for n in sorted(nets)]
    return "\n".join(["module chip(" + ", ".join(decl) + ");", *declarations, *lines, "endmodule", ""])


if __name__ == "__main__":
    main("Virtex-4", family="xc4v", db=DB, design_class=Design, writer=encode,
         reader=decode, check=readback)

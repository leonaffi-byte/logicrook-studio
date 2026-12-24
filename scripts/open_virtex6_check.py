# SPDX-License-Identifier: MPL-2.0
"""Read back used sites and reconstruct a simulation model from physical selections.

Placement identifies sites and signal names. The mux traceback supplies actual
connections. Compare the resulting functions with the original Yosys cells.
"""
from itertools import product

from open_virtex6_codec import DB, need
from open_virtex6_route import MUX, field, origin


def wire(n):
    return "n" + str(n) if isinstance(n, int) else "1'b" + n


def attribute(tiles, xy, bel, name):
    bits, enum = DB["bel"][bel][1][name]
    value = field(tiles.get(xy, 0), bits)
    if enum:
        for k, v in enum.items():
            if value == v:
                return k
        raise ValueError(f"unknown {bel}.{name} at {xy}")
    return value


def table_check(lut, inputs, expected, init):
    """Exhaustive local truth table, including tied or repeated physical inputs."""
    signals = sorted({s for s in inputs + expected if isinstance(s, int)})
    for values in product((0, 1), repeat=len(signals)):
        levels = dict(zip(signals, values))
        levels.update({"0": 0, "1": 1})
        idx = sum(levels[s] << j for j, s in enumerate(inputs))
        ref = sum(levels[s] << j for j, s in enumerate(expected))
        need((lut >> idx & 1) == (init >> ref & 1), "decoded truth table differs from Yosys")


def clock_sources(design, tiles):
    """Decode GIOB selections back to their bonded IBUF nets, indexed by leaf."""
    chip = design.chip
    cfg, mid = chip["cols"].index("cfg"), chip["mid"]
    inner = [max(i for i in range(cfg) if chip["cols"][i] == "io"), chip["cols"].index("io", cfg)]
    inputs = {}
    for kind, p, _ in design.items:
        if kind == "IBUF":
            ball = design.pins[design.labels[p["I"]]]
            inputs[tuple(design.pads[ball])] = p["O"]
    result = {}
    for slot in DB["clocks"]["slots"]:
        for lane, fields in enumerate(slot["inputs"]):
            if all(tiles.get((cfg, mid-2+row), 0) >> bit & 1 for row, bit in fields):
                # GIOB[0:3] south, GIOB[4:7] north. Alternate west and east.
                key = inner[lane % 2], mid-3+2*(lane//2), 1
                need(key in inputs and slot["leaf"] not in result, "invalid GIOB selection")
                result[slot["leaf"]] = inputs[key]
    need(len(result) == len(design.clocks.outputs), "missing clock selection")
    return result


def readback(design, tiles):
    actual = design.check(tiles)
    clocks = clock_sources(design, tiles)
    lines = []
    decl = []
    nets, regs = set(), set()
    for name, port in design.module["ports"].items():
        count = len(port["bits"])
        lo = port.get("offset", 0)
        hi = lo + count - 1
        if port.get("upto"):
            hi, lo = lo, hi
        width = f"[{hi}:{lo}] " if count > 1 else ""
        decl.append(port["direction"] + " " + width + name)
    raw = list(design.module["cells"].values())
    carry_above = {}
    for i, c in enumerate(raw):
        if c["type"] == "CARRY4":
            x, y = design.pos[i]
            carry_above[x, y + 1] = c["connections"]["CO"][3]

    def get(key):
        return attribute(tiles, xy, bel, key)

    def src(pin):
        node = origin(*xy, DB["bel"][bel][0][pin])
        if node in actual:
            return actual[node]
        bits, opts = MUX[node[2]]
        need(field(tiles.get(xy, 0), bits) == opts.get("TIE_1"), f"no pullup for {pin}")
        return "1"

    def output(pin, net):
        need(design.drivers.get(net) == (*xy, DB["bel"][bel][0][pin]), f"wrong output {pin}")

    def lookup(lut, ins):
        index = "{" + ",".join(map(wire, reversed(ins))) + "}"
        return f"(64'h{lut:016x} >> {index})"

    for i, cell in enumerate(raw):
        kind = cell["type"]
        if kind in ("LR_VRAM", "LR_VPRODUCT"):
            for values in cell["connections"].values():
                nets.update(n for n in values if isinstance(n, int))
            lines.extend(design.blocks[i].model(i, tiles, actual, wire))
            continue
        p = {n: v[0] if len(v) == 1 else v for n, v in cell["connections"].items()}
        for values in cell["connections"].values():
            nets.update(n for n in values if isinstance(n, int))
        init = int(cell.get("parameters", {}).get("INIT", "0").replace("x", "0"), 2)
        if kind in ("IBUF", "IOBUF", "OBUFT", "OBUF"):
            label = design.labels[p["IO" if kind == "IOBUF" else "I" if kind == "IBUF" else "O"]]
            x, y, n = design.pads[design.pins[label]]
            xy, bel = (x, y), f"io.IOB[{n}]"
            need(get("PULL") == "NONE", "unexpected pull resistor")
            if kind in ("IBUF", "IOBUF"):
                need(get("IBUF_MODE") == "CMOS", "input mode")
                if p["O"] not in design.clocks.inputs:
                    bel = f"io.ILOGIC[{n}]"
                    output("O", p["O"])
                    bel = f"io.IOB[{n}]"
                lines.append(f"assign {wire(p['O'])} = {label};")
            if kind != "IBUF":
                codes = design.drive_codes
                need(get("OUTPUT_ENABLE") == 3 and get("V6_PDRIVE") == codes["PDRIVE"]
                     and get("V6_NDRIVE") == codes["NDRIVE"] and get("V6_NSLEW") == codes["NSLEW_SLOW"]
                     and get("V6_PSLEW") == codes["PSLEW_SLOW"] and get("V6_OUTPUT_MISC") == codes["OUTPUT_MISC"],
                     "expected CMOS 12 mA slow")
                bel = f"io.OLOGIC[{n}]"
                need(get("DDR3_BYPASS") and not get("FFT_SRVAL"), "output bypass")
                need(get("V5_MUX_O") == "D1" and get("V5_MUX_T") == "T1", "pad output mux")
                data, tri = src("D1"), src("T1")
                need(data == p["I"] and not get("D1"), "wrong pad data")
                enable = get("T1")
                need((tri == "1" and p.get("T", "0") == str(1 ^ enable)) or
                     (not enable and tri == p.get("T")), "wrong pad tristate")
                lines.append(f"assign {label} = ({wire(tri)} ^ 1'b{enable}) ? 1'bz : {wire(data)};")
            continue
        if kind == "BUFG":
            leaf = design.clocks.outputs[p["O"]][1]
            need(clocks.get(leaf) == p["I"], "wrong BUFG source")
            lines.append(f"assign {wire(p['O'])} = {wire(p['I'])};")
            continue
        xy = design.pos[i]
        bel = design.slice(xy)
        if kind == "INV" or kind.startswith("LUT"):
            ins = [src("A" + str(j)) for j in range(1, 7)]
            ref = [p["I"]] if kind == "INV" else [p[f"I{j}"] for j in range(int(kind[-1]))]
            lut = get("A6LUT")
            table_check(lut, ins, ref, 1 if kind == "INV" else init)
            output("A", p["O"])
            lines.append(f"assign {wire(p['O'])} = {lookup(lut, ins)};")
        elif kind in ("MUXF7", "MUXF8"):
            if kind == "MUXF7":
                need(get("MUX_COUT") == "F7", "missing F7")
                sel, pins = src("CX"), "DC"
                output("CMUX", p["O"])
            else:
                need(get("MUX_BOUT") == "F8" and src("CX") == src("AX") == "1", "missing F8 or wrong F7 selects")
                sel, pins = src("BX"), "CA"
                output("BMUX", p["O"])
            need(sel == p["S"], "wrong mux selector")
            data = []
            for j, pin in enumerate(pins):
                ins = [src(pin + str(t)) for t in range(1, 7)]
                lut = get(pin + "6LUT")
                table_check(lut, ins, [p[f"I{j}"]], 2)
                data.append(lookup(lut, ins))
            lines.append(f"assign {wire(p['O'])} = {wire(sel)} ? {data[1]} : {data[0]};")
        elif kind.startswith("FD"):
            need(get("MUX_FFA") == "AX" and not get("FFA_LATCH"), "FF mode")
            clk = DB["bel"][bel][0]["CLK"]
            bits, choices = MUX[clk]
            slot, h = design.clocks.outputs[p["C"]]
            x, y = xy
            cfg = design.chip["cols"].index("cfg")
            region = y // 40
            for column, fields in ((cfg, slot["rows"]["W" if x < cfg else "E"]),
                                   (x, slot["leaves"]["S" if y%40 < 20 else "N"])):
                for offset, bit in fields:
                    row = design.chip["height"]+region if offset < 0 else 40*region+offset
                    need(tiles.get((column, row), 0) >> bit & 1, "broken BUFHCE or leaf path")
            need(field(tiles[xy], bits) == choices[f"LCLK[{h}]"] and get("CLK") == kind.endswith("_1"), "FF clock")
            edge = "negedge" if get("CLK") else "posedge"
            kind = kind.removesuffix("_1")
            d = src("AX")
            ce = src("CE") if get("FF_CE_ENABLE") else "1"
            sr = src("SR") if get("FF_SR_ENABLE") else "0"
            sync, start, value = get("FF_SR_SYNC"), get("FFA_INIT"), get("FFA_SRVAL")
            rst = next(p[n] for n in ("R", "S", "CLR", "PRE") if n in p)
            need((d, ce, sr, start, sync, value) ==
                 (p["D"], p["CE"], rst, init, kind in ("FDRE", "FDSE"), kind in ("FDPE", "FDSE")),
                 "wrong register function")
            output("AQ", p["Q"])
            q = wire(p["Q"])
            regs.add(p["Q"])
            lines.append(f"initial {q} = 1'b{start};")
            extra = f" or posedge {wire(sr)}" if not sync and sr != "0" else ""
            lines.append(f"always @({edge} {wire(p['C'])}{extra}) if ({wire(sr)}) {q} <= 1'b{value}; "
                         f"else if ({wire(ce)}) {q} <= {wire(d)};")
        elif kind == "CARRY4":
            if get("CYINIT") == "CIN":
                ci = carry_above.get(xy)
                need(ci == p["CI"] and p["CYINIT"] == "0", "carry cascade")
            else:
                pre = get("PRECYINIT")
                ci = src("AX") if pre == "AX" else pre[-1]
                need(ci == p["CYINIT"] and p["CI"] == "0", "initial carry")
            for j, a in enumerate("ABCD"):
                lut = get(a + "6LUT")
                ins = [src(a + str(t)) for t in range(1, 7)]
                need(get("MUX_" + a + "CY0") == "O5", "carry data mux")
                for key, inputs in (("S", ins), ("DI", ins[:5])):
                    expected = p[key][j]
                    table_check(lut, inputs, ["0" if expected == "x" else expected], 2)
                s, di = lookup(lut, ins), lookup(lut, ins[:5])
                co, out = p["CO"][j], p["O"][j]
                select = get("MUX_" + a + "OUT")
                for signal, mode in ((co, "CY"), (out, "XOR")):
                    if signal in design.used:
                        need(select == mode, "carry output mux")
                        output(a + "MUX", signal)
                lines.append(f"assign {wire(out)} = {s} ^ {wire(ci)};")
                lines.append(f"assign {wire(co)} = ({s} & 1'b1) ? {wire(ci)} : {di};")
                ci = co
        else:
            raise ValueError(f"cannot check {kind}")
    declarations = [("reg " if n in regs else "wire ") + wire(n) + ";" for n in sorted(nets)]
    return "\n".join(["module chip(" + ", ".join(decl) + ");", *declarations, *lines, "endmodule", ""])

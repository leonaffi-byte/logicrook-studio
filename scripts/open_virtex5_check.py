# SPDX-License-Identifier: MPL-2.0
"""Read back used sites and reconstruct a simulation model from physical selections.

Placement identifies sites and signal names. The mux traceback supplies actual
connections. Compare the resulting functions with the original Yosys cells.
"""
from itertools import product

from open_virtex5_codec import DB, need
from open_virtex5_route import MUX, field, origin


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


def readback(design, tiles):
    actual = design.check(tiles)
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
        need(field(tiles.get(xy, 0), bits) == opts.get("PULLUP"), f"no pullup for {pin}")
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
                need(get("IBUF_MODE") == "CMOS" and not get("I_INV"), "input mode")
                if p["O"] not in design.clocks.inputs:
                    bel = f"io.ILOGIC[{n}]"
                    output("O", p["O"])
                    need(not get("I_DELAY_ENABLE"), "input delay enabled")
                    bel = f"io.IOB[{n}]"
                lines.append(f"assign {wire(p['O'])} = {label};")
            if kind != "IBUF":
                codes = design.drive_codes
                need(get("OUTPUT_ENABLE") == 3 and get("V4_PDRIVE") == codes["PDRIVE"]
                     and get("V4_NDRIVE") == codes["NDRIVE"] and get("V5_NSLEW") == codes["NSLEW_SLOW"]
                     and get("V5_PSLEW") == codes["PSLEW_SLOW"] and get("V5_OUTPUT_MISC") == codes["OUTPUT_MISC"],
                     "expected CMOS 12 mA slow")
                bel = f"io.OLOGIC[{n}]"
                need(get("V5_MUX_O") == "D1" and get("V5_MUX_T") == "T1", "pad output mux")
                data, tri = src("D1"), src("T1")
                need(data == p["I"] and not get("D1"), "wrong pad data")
                enable = get("T1")
                need((tri == "1" and p.get("T", "0") == str(1 ^ enable)) or
                     (not enable and tri == p.get("T")), "wrong pad tristate")
                lines.append(f"assign {label} = ({wire(tri)} ^ 1'b{enable}) ? 1'bz : {wire(data)};")
            continue
        if kind == "BUFG":
            need(p["I"] in design.clocks.inputs and p["O"] in design.clocks.outputs, "BUFG")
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
        elif kind.startswith("FD"):
            need(get("MUX_FFA") == "AX" and not get("FF_LATCH") and not get("FF_REV_ENABLE"), "FF mode")
            clk = DB["bel"][bel][0]["CLK"]
            bits, choices = MUX[clk]
            h = design.clocks.outputs[p["C"]][1]
            need(field(tiles[xy], bits) == choices[f"HCLK[{h}]"] and get("CLK") == kind.endswith("_1"), "FF clock")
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

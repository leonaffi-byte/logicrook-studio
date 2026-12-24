# SPDX-License-Identifier: MPL-2.0
"""Read back used sites and reconstruct a simulation model from physical selections.

Placement identifies sites and signal names. The mux traceback supplies actual
connections. Compare the resulting functions with the original Yosys cells.
"""
from open_virtex6_check import table_check, wire

from open_virtex7_codec import DB, need
from open_virtex6_route import field
from open_virtex7_route import MUX, origin


def attribute(tiles, xy, bel, name):
    bits, enum = DB["bel"][bel][1][name]
    value = field(tiles.get(xy, 0), bits)
    if enum:
        for k, v in enum.items():
            if value == v:
                return k
        raise ValueError(f"unknown {bel}.{name} at {xy}")
    return value


def clock_path(chip, tiles, xy, g):
    """Follow the selected leaf back to its BUFHCE, repeater chain and BUFG."""
    x, y = xy
    spine, mid = chip["cols"].index("clk"), 50*chip["clk"]
    r, local = divmod(y, 50)
    slot = DB["clocks"][g]

    def active(column, row, bit):
        need(tiles.get((column, row), 0) >> bit & 1, f"broken clock at X{column}Y{row}")

    for offset, bit in slot["leaves"]["N" if local >= 25 else "S"]:
        active((x & ~1)+offset, chip["height"]+r, bit)
    for offset, bit in slot["rows"]["E" if x > spine else "W"]:
        active(spine, chip["height"]+r if offset < 0 else r*50+21+offset, bit)
    # Traverse from the leaf region toward the clock spine's central BUFGs.
    step = 1 if r < chip["clk"] else -1
    for region in range(r, chip["clk"] if step == 1 else chip["clk"]-1, step):
        for delta in (12, 36):
            base = region*50+delta
            if region == r and (delta == 12) == (step == 1):
                continue
            for key in ("S" if step == 1 else "N", "enableS", "enableN"):
                offset, bit = slot["repeat"][key]
                active(spine, base+offset, bit)
    for offset, bit in slot["inputs"]:
        active(spine, mid-4+offset, bit)


def readback(design, tiles):
    actual = design.check(tiles)
    clocks = design.clocks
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
        p = {n: v[0] if len(v) == 1 else v for n, v in cell["connections"].items()}
        for values in cell["connections"].values():
            nets.update(n for n in values if isinstance(n, int))
        if i in design.blocks:
            block = design.blocks[i]
            lines.extend(block.model(i, tiles, actual, wire))
            if kind == "LR_VRAM":
                for port in block.ports:
                    clock_path(design.chip, tiles, block.xy, clocks.outputs[p["CLK"+port]][1])
            continue
        init = int(cell.get("parameters", {}).get("INIT", "0").replace("x", "0"), 2)
        if kind in ("IBUF", "IOBUF", "OBUFT", "OBUF"):
            label = design.labels[p["IO" if kind == "IOBUF" else "I" if kind == "IBUF" else "O"]]
            x, y, n = design.pads[design.pins[label]]
            bank = design.chip["banks"][f"{x},{y//50}"]
            shape = "s" if y%50 == 0 else "n" if y%50 == 49 else "pair"
            site = f"io_{bank}_{shape}"
            xy, bel = (x, y), f"{site}.IOB[{n}]"
            need(get("PULL") == "NONE", "unexpected pull resistor")
            if kind in ("IBUF", "IOBUF"):
                need(get("IBUF_MODE") == ("CMOS" if design.standard == "LVCMOS18" else "CMOS_HV"), "input mode")
                bel = f"{site}.ILOGIC[{n}]"
                need(get("ZINV_D"), "input inversion")
                output("O", p["O"])
                bel = f"{site}.IOB[{n}]"
                lines.append(f"assign {wire(p['O'])} = {label};")
            if kind != "IBUF":
                codes = DB["drive"][bank][design.standard]
                drive, slew = ("V7_", "V6_") if bank == "hp" else ("HR_", "HR_")
                need(get("OUTPUT_ENABLE") == 3 and get(drive + "PDRIVE") == codes["PDRIVE"]
                     and get(drive + "NDRIVE") == codes["NDRIVE"] and get(slew + "NSLEW") == codes["NSLEW_SLOW"]
                     and get(slew + "PSLEW") == codes["PSLEW_SLOW"],
                     "expected CMOS 12 mA slow")
                bel = f"{site}.OLOGIC[{n}]"
                need(not get("RANK3_USED"), "output bypass")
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
            slot = DB["clocks"][leaf]
            sink = clocks.x, clocks.mid-4, slot["pin"]
            need(actual.get(sink) == p["I"], "wrong BUFG source")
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
            need(get("MUX_FFA") == "AX" and not get("FF_LATCH"), "FF mode")
            clk = DB["bel"][bel][0]["CLK"]
            bits, choices = MUX[clk]
            code = field(tiles[xy], bits)
            leaf = next((g for g in range(len(DB["clocks"])) if choices[f"LCLK[{g}]"] == code), None)
            need(leaf == clocks.outputs[p["C"]][1] and get("CLK") == kind.endswith("_1"), "FF clock")
            clock_path(design.chip, tiles, xy, leaf)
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

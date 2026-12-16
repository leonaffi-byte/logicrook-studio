#!/usr/bin/env python3
# ecp_vlog_run.py [--config <design.config> --hard <hard.v>] <ecp_vlog.py arguments>   Project Trellis' tools/ecp_vlog.py
# (ECP5 bitstream -> Verilog) with the current pytrellis (Chip.get_routing_graph() now takes (include_lutperm_pips,
# split_slice_mode) without defaults), plus block RAM and multipliers: ecp_vlog leaves EBRs as an empty module and
# does not handle DSPs, and Trellis cannot
# decode their settings from a bitstream (an EBR's bits span several tiles that are decoded one by one, which gives
# conflicting values). With --config, the text configuration the bitstream was packed from (check.sh verifies that
# ecppack reproduces the bitstream from it), each EBR instance gets its settings, its initial contents
# (<hard.v dir>/<instance>.mem, 2048 9-bit words) and the constants tied to its unrouted inputs in the CIB (found by
# walking the routing graph up from each pin to its CIB J wire) as defparams in <hard.v> (relative: they go into the
# decompiled module), for lib/ecp5/ebr_sim.v; each MULT18 likewise, for lib/ecp5/dsp_sim.v (an ALU54 in use stops here: not
# modelled). With --names <file> (formal check) also the routing wires of every net; an ALU54 then is a black box instance.
# Every other block in use (PLL, IOLOGIC, oscillator, ...; HARD_BELS) becomes an ECP5_HARD_<kind> instance with its settings as defparams (those lib/ecp5/hard_sim.v declares;
# all of them in --names); a block not in use is left out, which also removes the noise ecp_vlog prints for it. Each pad gets a "// pad {json}" line in <hard.v>: its type and
# the drivers of its data and output enable, also those ecp_vlog drops as "passed-through" (a pad's T driven straight from another pad).
# Env: TRELLIS (prjtrellis checkout, default /root/lattice/prjtrellis), PYTRELLIS (default /opt/lattice-oss/lib/trellis).
import contextlib, io, json, os, re, sys, types
T = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
for p in (os.environ.get("PYTRELLIS", "/opt/lattice-oss/lib/trellis"), T + "/util/common", T + "/timing/util", T + "/tools"):
    sys.path.insert(0, p)
import pytrellis
_grg = pytrellis.Chip.get_routing_graph
pytrellis.Chip.get_routing_graph = lambda self, lutperm=False, split=False: _grg(self, lutperm, split)
import ecp_vlog

# input pins of the EBR model (lib/ecp5/ebr_sim.v), in the order of its TIE_MASK / TIE_VAL bits
EBR_IN = ([f"DI{p}{i}" for p in "AB" for i in range(18)] + [f"AD{p}{i}" for p in "AB" for i in range(14)] +
          [f"{s}{p}" for p in "AB" for s in ("CE", "OCE", "CLK", "WE", "RST")] + [f"CS{p}{i}" for p in "AB" for i in range(3)])
# input pins of the multiplier model (lib/ecp5/dsp_sim.v), likewise
DSP_IN = ([f"{p}{i}" for p in "ABC" for i in range(18)] + ["SIGNEDA", "SIGNEDB", "SOURCEA", "SOURCEB"] +
          [f"{s}{i}" for s in ("CE", "CLK", "RST") for i in range(4)] + [f"SRI{p}{i}" for p in "AB" for i in range(18)])
DSP_OUT = ([f"P{i}" for i in range(36)] + [f"RO{p}{i}" for p in "ABC" for i in range(18)] +
           [f"SRO{p}{i}" for p in "AB" for i in range(18)] + ["SIGNEDP"])
# the ALU54 (formal check only: a black box there, lib/ecp5 has no model of its opcodes)
ALU_IN = ([f"{p}{i}" for p, n in (("A", 36), ("B", 36), ("MA", 36), ("MB", 36), ("C", 54), ("CFB", 54), ("CIN", 54)) for i in range(n)] +
          [f"OP{i}" for i in range(11)] + ["SIGNEDIA", "SIGNEDIB", "SIGNEDCIN"] + [f"{s}{i}" for s in ("CE", "CLK", "RST") for i in range(4)])
ALU_OUT = ([f"R{i}" for i in range(54)] + [f"CO{i}" for i in range(54)] +
           ["EQZ", "EQZM", "EQOM", "EQPAT", "EQPATB", "OVER", "UNDER", "OVERUNDER", "SIGNEDR"])
DSP_REGS = {f"REG_{r}_{k}": d for r in ("INPUTA", "INPUTB", "INPUTC", "PIPELINE", "OUTPUT")
            for k, d in (("CLK", "NONE"), ("CE", "CE0"), ("RST", "RST0"))}
captured = {"insts": set()}


def slice_mux(instname, wire, names):
    """which of the tile's <names> drives the slice's <wire>: walks up the configured connection graph"""
    m = re.fullmatch(r"R(\d+)C(\d+)_SLICE(.)", instname)
    z = "ABCD".index(m.group(3))
    g = captured["graph"]
    todo = [ecp_vlog.Node(y=int(m.group(1)), x=int(m.group(2)), id=ecp_vlog.Ident.from_label(captured["rgraph"], f"{wire}{z}_SLICE"))]
    seen = set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        if n.name in names:
            return n.name
        todo += g.edges_rev.get(n, ())
    return None


def slice_instance(self, instname):
    """ecp_vlog's instance plus what it leaves out: clock and LSR settings live in the enums of the tile's CLK0 / CLK1, LSR0 / LSR1
    (each slice's MUXCLK / MUXLSR picks one), the write clock of the distributed RAM in CLK1, its write enable inversion in SLICEA
    only (A and B share them)"""
    cfg = {e.name: e.value for e in self.tiledata.cfg.cenums}
    clk, lsr = slice_mux(instname, "CLK", ("CLK0", "CLK1")), slice_mux(instname, "LSR", ("LSR0", "LSR1"))
    extra = {"CLKMUX": cfg.get(f"{clk}.CLKMUX"), "LSRMUX": cfg.get(f"{lsr}.LSRMUX"), "SRMODE": cfg.get(f"{lsr}.SRMODE")}
    if cfg.get(self.module_name + ".MODE") == "DPRAM":
        # the write enable's inversion from the text configuration: Trellis does not give it back from the bitstream (its one bit is shared; the enum is missing in the decoded tile)
        m = re.fullmatch(r"R(\d+)C(\d+)_SLICE.", instname)
        text = by_loc.get((int(m.group(1)), int(m.group(2))), {})
        extra.update(WCKMUX=cfg.get("CLK1.CLKMUX"), WREMUX=cfg.get("SLICEA.WREMUX", text.get("SLICEA.WREMUX")))
    own = io.StringIO()
    with contextlib.redirect_stdout(own):
        self._print_parameters({"K0_INIT": "LUT0_INITVAL", "K1_INIT": "LUT1_INITVAL"})
    params = [f'  .{name}("{value}")' for name, value in extra.items() if value is not None]
    print("ECP5_SLICE #(")
    print(",\n".join(params + ([own.getvalue().rstrip()] if own.getvalue().strip() else [])))
    print(f") {instname} (")
    self._print_pins()
    print(");\n")


_create_from_node = ecp_vlog.Module.create_from_node.__func__


def create_from_node(cls, node, tiles_by_loc):
    """ecp_vlog looks for an EBR's bits only in a tile typed MIB_EBR*; on the 85k dies the EBRs beside the centre clock column sit in
    EBR_CMUX_* tiles, which hold their EBR0 words too (Trellis tiledata), and ecp_vlog stopped with "Tile type MIB_EBR not found"."""
    if node.name.startswith("EBR"):
        for td in tiles_by_loc[node.x, node.y]:
            if td.tile.info.type.startswith(("MIB_EBR", "EBR_CMUX")):
                return ecp_vlog.EBRModule(node.name, td, {})
    return _create_from_node(cls, node, tiles_by_loc)


def hard_instance(cell):	# no parameters on the instance: they come from --config as defparams
    def print_instance(self, instname):
        captured["insts"].add(instname)
        print(f"{cell} {instname} (")
        self._print_pins()
        print(");\n")
    return print_instance


class Mult18Module(ecp_vlog.Module):
    input_pins = DSP_IN
    output_pins = DSP_OUT
    print_definition = classmethod(lambda cls: None)
    print_instance = hard_instance("ECP5_MULT18")


class Alu54Module(ecp_vlog.Module):
    input_pins = ALU_IN
    output_pins = ALU_OUT
    print_definition = classmethod(lambda cls: None)
    print_instance = hard_instance("ECP5_ALU54")


def dsp_config(tiles, groups, row, col, bel):
    """settings of DSP bel <bel> (MULT18_k, ALU54_k) at (row, col): from the tile group that holds its tile"""
    for g, members in groups.items():
        if any(t.startswith(f"MIB_R{row}C{col}:") for t in members) and f"{bel}.MODE" in tiles[g]:
            return {n.split(".", 1)[1]: v for n, v in tiles[g].items() if n.startswith(bel + ".")}
    return {}


def read_config(path):
    tiles, bram, groups, cur, words = {}, {}, {}, None, None
    for line in open(path):
        line = line.strip()
        if line.startswith(".tile ") or line.startswith(".tile_group "):	# a group (EBR, DSP): named by its first tile
            cur = tiles.setdefault(line.split()[1], {}); words = None
            if line.startswith(".tile_group "):
                groups[line.split()[1]] = line.split()[1:]
        elif line.startswith(".bram_init "):
            words = bram.setdefault(int(line.split()[1]), []); cur = None
        elif line.startswith("."):
            cur = words = None
        elif words is not None and line:
            words += [int(w, 16) for w in line.split()]
        elif cur is not None and (line.startswith("enum: ") or line.startswith("word: ")):
            _, name, value = line.split(None, 2)
            cur[name] = value
    return tiles, bram, groups


def cib_constant(rgraph, wire, tiles):
    """the constant a CIB drives into an unrouted bel input: walk up to the CIB J wire, read CIB.J<x>MUX"""
    todo, seen = [wire], set()
    while todo:
        w = todo.pop(0)
        key = (w.loc.x, w.loc.y, w.id)
        if key in seen or len(seen) > 200:
            continue
        seen.add(key)
        name = rgraph.to_str(w.id)
        if re.fullmatch(r"J([A-D]|CE|LSR|CLK)[0-7]", name):
            for tname, cfg in tiles.items():
                if re.match(rf"V?CIB_R{w.loc.y}C{w.loc.x}:", tname) and f"CIB.{name}MUX" in cfg:
                    v = cfg[f"CIB.{name}MUX"]
                    if v not in ("0", "1"):
                        return None
                    # nextpnr ties CLK and LSR high with the value "0" (bitstream.cc tie_cib_signal)
                    return 1 if name.startswith(("JCLK", "JLSR")) else int(v)
            return None
        rw = rgraph.tiles[w.loc].wires[w.id]
        for a in rw.uphill:
            todo.append(rgraph.tiles[a.loc].arcs[a.id].source)
    return None


def ties(rgraph, tiles, row, col, belname, pins):
    """TIE_MASK, TIE_VAL: the inputs of bel <belname> at (row, col) that the CIB ties to a constant"""
    rt = rgraph.tiles[pytrellis.Location(col, row)]
    bel = next(b for bid, b in rt.bels.items() if rgraph.to_str(bid) == belname)
    mask = val = 0
    for pid, (wire, _) in bel.pins.items():
        pin = rgraph.to_str(pid)
        if pin in pins:
            c = cib_constant(rgraph, wire, tiles)
            if c is not None:
                mask |= 1 << pins.index(pin); val |= c << pins.index(pin)
    return mask, val


def write_hard(chip, rgraph, config, out):
    """defparams of the EBR and multiplier instances in the netlist, EBR contents as <instance>.mem next to <out>"""
    tiles, bram, groups = config
    d = os.path.dirname(os.path.abspath(out))
    v = []
    for inst in sorted(captured["insts"]):
        m = re.fullmatch(r"R(\d+)C(\d+)_((MULT18|ALU54)_\d)", inst)
        if not m:
            continue
        row, col, bel = int(m.group(1)), int(m.group(2)), m.group(3)
        c = dsp_config(tiles, groups, row, col, bel)
        if m.group(4) == "ALU54":
            p = dict(c)
            pins = ALU_IN
        else:
            p = {n: c.get(n, d) for n, d in DSP_REGS.items()}
            p.update(MODE=c.get("MODE", "NONE"), SOURCEB_MODE=c.get("SOURCEB_MODE", "B_SHIFT"), CIBOUT_BYP=c.get("CIBOUT_BYP", "OFF"),
                     RESETMODE=c.get("RESETMODE", "SYNC"), GSR=c.get("GSR", "ENABLED"), **{f"CLK{i}_DIV": c.get(f"CLK{i}_DIV", "ENABLED") for i in range(4)})
            pins = DSP_IN
        mask, val = ties(rgraph, tiles, row, col, bel, pins)
        v += [f'defparam {inst}.{n} = "{x}";' for n, x in p.items()]
        v += [f"defparam {inst}.TIE_MASK = {len(pins)}'d{mask};", f"defparam {inst}.TIE_VAL = {len(pins)}'d{val};"]
    for tname, cfg in sorted(tiles.items()):
        m = re.match(r"MIB_R(\d+)C(\d+):", tname)
        for k in range(4):
            mode = cfg.get(f"EBR{k}.MODE")
            if not m or mode in (None, "NONE"):
                continue
            row, col = int(m.group(1)), int(m.group(2))
            inst = f"R{row}C{col}_EBR{k}"
            if inst not in captured["insts"]:
                continue
            g = lambda n, dflt: cfg.get(f"EBR{k}.{n}", dflt)
            wid = int(g("WID", "0" * 9)[::-1], 2)	# nextpnr writes the WID bit-reversed
            mem = os.path.join(d, inst + ".mem")
            with open(mem, "w") as f:
                f.write("\n".join(f"{x:03x}" for x in (bram.get(wid) or [0] * 2048)) + "\n")
            p = {"MODE": mode, "DATA_WIDTH_A": g("DP16KD.DATA_WIDTH_A", "18"), "DATA_WIDTH_B": g("DP16KD.DATA_WIDTH_B", "18"),
                 "DATA_WIDTH_R": g("PDPW16KD.DATA_WIDTH_R", "36"), "WRITEMODE_A": g("DP16KD.WRITEMODE_A", "NORMAL"),
                 "WRITEMODE_B": g("DP16KD.WRITEMODE_B", "NORMAL"), "REGMODE_A": g("REGMODE_A", "NOREG"),
                 "REGMODE_B": g("REGMODE_B", "NOREG"), "RESETMODE": g("RESETMODE", "SYNC"), "INITFILE": mem}
            for s in ("CLKA", "CLKB", "RSTA", "RSTB", "WEA", "WEB", "CEA", "CEB", "OCEA", "OCEB"):
                p[s + "MUX"] = g(s + "MUX", s)
            for s in ("A", "B"):	# printed MSB first, bit-reversed by nextpnr: the value of {CS2, CS1, CS0}
                p["CSDECODE_" + s] = int(g("CSDECODE_" + s, "000")[::-1], 2)
            p["TIE_MASK"], p["TIE_VAL"] = ties(rgraph, tiles, row, col, f"EBR{k}", EBR_IN)	# constants on unrouted inputs
            for n, x in p.items():
                x = f"{len(EBR_IN)}'d{x}" if n.startswith("TIE_") else (f"3'd{x}" if n.startswith("CSDECODE") else f'"{x}"')
                v.append(f"defparam {inst}.{n} = {x};")
    declared = model_params()
    for inst, c in sorted(captured.get("settings", {}).items()):
        k = used[inst]
        if inst not in captured["insts"]:
            continue
        for n, x in sorted(c.items()):
            n = n.replace(".", "_")
            if n in declared.get(k, {}):
                if declared[k][n]:
                    x = hard_value(n, x) if re.fullmatch(r"[01]+", x) and n != "DIV" else int(x)
                    v.append(f"defparam {inst}.{n} = {x};")
                else:
                    v.append(f'defparam {inst}.{n} = "{x}";')
    captured["pads"] = pad_records(captured["width"], tiles)
    v += ["// pad " + json.dumps(r) for r in captured["pads"]]
    # what drives each clock buffer, for the wrapper (ecp5_wrap.py): ecp_vlog drops these connections from its module
    v += [f"// dcc {clko.lstrip(chr(92))} {root.lstrip(chr(92))}" for clko, root in sorted(clock_buffers().items())]
    open(out, "w").write("\n".join(v) + "\n")


def clock_buffers():
    """the input net of each clock buffer: ecp_vlog drops these pass-through connections from its module"""
    dcc = {}
    for comp in captured["graph"].get_components():
        roots = [n for n in comp.get_roots() if ecp_vlog.filter_node(n)]
        if len(roots) == 1:
            dcc.update((n.mod_name + "$CLKO", str(roots[0])) for n in comp.nodes if n.pin_name == "CLKI" and "DCC" in n.mod_name)
    return dcc


def all_ties(y, x, name):
    """the inputs of a bel that the CIB ties to a constant"""
    rg, tiles = captured["rgraph"], captured["tiles"]
    rt = rg.tiles[pytrellis.Location(x, y)]
    res = {}
    for bid, b in rt.bels.items():
        if rg.to_str(bid) == name:
            for pid, (wire, _) in b.pins.items():
                c = cib_constant(rg, wire, tiles)
                if c is not None:
                    res[rg.to_str(pid)] = c
    return res


def write_names(path):
    # (formal check) every net of the decompiled netlist with the routing wires it covers, {root: [[x, y, wire], ...]},
    # under "multi-root" the nets ecp_vlog could not print (several roots), under "dcc" the input of each clock buffer
    res, multi = {}, []
    for comp in captured["graph"].get_components():
        roots = sorted(n for n in comp.get_roots() if ecp_vlog.filter_node(n))
        if len(roots) == 1:
            res[str(roots[0])] = [[n.x, n.y, n.name] for n in comp.nodes if n.pin is None]
        elif len(roots) > 1 and any(ecp_vlog.filter_node(n) for n in comp.get_leaves()):
            multi.append([str(n) for n in roots])
    res["multi-root"], res["dcc"] = multi, clock_buffers()
    res["hard"] = {}
    for i in used:
        y, x, name = re.fullmatch(r"R(\d+)C(\d+)_(.*)", i).groups()
        res["hard"][i] = dict(kind=used[i], cfg=captured.get("settings", {}).get(i, {}), ties=all_ties(int(y), int(x), name))
    res["pads"] = captured.get("pads", [])
    res["banks"] = captured.get("banks", {})
    with open(path, "w") as f:
        json.dump(res, f)


# ---- blocks other than slices, EBR and DSP
HARD_BELS = ((r"EHXPLL_(LL|LR|UL|UR)", "PLL"), (r"OSCG?", "OSC"), (r"GSR", "GSR"), (r"JTAGG", "JTAGG"), (r"SEDGA|SED", "SEDGA"), (r"DTR", "DTR"), (r"USRMCLK|CCLK", "USRMCLK"),
             (r"S?IOLOGIC[A-D]", "IOLOGIC"), (r"DCS\d", "DCS"), (r"[LRTB]DCC\d+", "DCC"), (r"CLKDIV\d", "CLKDIV"), (r"(BRG)?ECLKSYNC\d\w*", "ECLKSYNC"), (r"ECLKBRIDGECS\d", "ECLKBRIDGE"),
             (r"DLLDEL\w*", "DLLDEL"), (r"DDRDLL\w*", "DDRDLL"), (r"DQSBUF\w*", "DQSBUF"), (r"DCU\d?", "DCU"), (r"EXTREF\w*", "EXTREF"), (r"PCSCLKDIV\d", "PCSCLKDIV"))
HARD_BELS = [(re.compile(a), b) for a, b in HARD_BELS]
_kinds = {}
used = {}	# instance name -> kind
by_loc = {}	# (row, col) -> the settings of the tiles there


def bel_kind(name):
    if name not in _kinds:
        _kinds[name] = next((k for r, k in HARD_BELS if r.fullmatch(name)), None)
    return _kinds[name]


NO_TILE = types.SimpleNamespace(cfg=types.SimpleNamespace(cenums=[], cwords=[]))	# print_verilog lists the settings no module took


class HardModule(ecp_vlog.Module):
    input_pins = []
    output_pins = []
    print_definition = classmethod(lambda cls: None)

    def print_instance(self, instname):
        captured["insts"].add(instname)
        print(f"ECP5_HARD_{bel_kind(self.module_name)} {instname} (")
        self._print_pins()
        print(");\n")


def index_config(tiles, groups):
    for t, cfg in tiles.items():
        for name in groups.get(t, [t]):
            m = re.search(r"R(\d+)C(\d+):", name)
            if m:
                by_loc.setdefault((int(m.group(1)), int(m.group(2))), {}).update(cfg)


def pic_loc(y, x, p, width):
    """where nextpnr writes the settings of pad <p> at (y, x) and of its IOLOGIC (bitstream.cc get_pic_tile)"""
    if y == 0:
        return (1, x) if p == "A" else (1, x + 1)
    if x == 0 or x == width - 1:
        return (y, x) if p in "AB" else (y + 2, x)
    return (y, x) if p == "A" else (y, x + 1)


def pio_loc(y, x, p, width):
    """likewise get_pio_tile: pull, drive, slew rate"""
    if y == 0:
        return (0, x) if p == "A" else (0, x + 1)
    if x == 0 or x == width - 1:
        return (y + 1, x)
    return (y, x) if p == "A" else (y, x + 1)


def anywhere(prefix):
    res = {}
    for cfg in by_loc.values():	# some settings are written to two tiles (OSC.DIV): they must agree
        for k, v in cfg.items():
            if k.startswith(prefix):
                if res.get(k[len(prefix):], v) != v:
                    sys.exit(f"ecp_vlog_run.py: {k} is {res[k[len(prefix):]]} in one tile, {v} in another")
                res[k[len(prefix):]] = v
    return res


def at(loc, prefix=""):
    return {k[len(prefix):]: v for k, v in by_loc.get(loc, {}).items() if k.startswith(prefix)}


def hard_settings(name, y, x, width):
    """the settings of a block in the text configuration, nothing if it is not in use"""
    k = bel_kind(name)
    if k == "IOLOGIC":
        return at(pic_loc(y, x, name[-1], width), f"IOLOGIC{name[-1]}.")
    if k == "PLL":
        for loc in ((y + 1, x), (y, x - 1), (y, x + 1)):
            if by_loc.get(loc, {}).get("MODE") == "EHXPLLL":
                return {n: v for n, v in by_loc[loc].items() if "." not in n}
        return {}
    if k == "DCC":
        return at((y, x), f"DCC_{name[0]}{name[4:]}.")
    if k == "DCS":
        return at((y, x), name + ".")
    if k == "CLKDIV":
        return anywhere(f"CLKDIV_{'R' if x > 5 else 'L'}{name[-1]}.") if f"CLKDIV_{'R' if x > 5 else 'L'}{name[-1]}.DIV" in {n for c in by_loc.values() for n in c} else {}
    if k == "ECLKSYNC":
        return anywhere(name + ".")
    if k == "USRMCLK":
        c = anywhere("CCLK.")
        return c if c.get("MODE") == "USRMCLK" else {}
    if k == "PCSCLKDIV":
        v = at((y + 1, x)).get(f"PCSCLKDIV{name[-1]}.GSR")	# nextpnr wrote it without ".GSR" until patches/nextpnr-ecp5/fix-serdes-clocks.patch
        return {"GSR": v} if v else {}
    if k == "DLLDEL":	# in the side's ECLK tile, named by the bel's row against that tile's row (nextpnr bitstream.cc, Trellis fuzzer 132-dlldel)
        r = x > 5
        names = ("20", "21", "30", "31") if r else ("70", "71", "60", "61")
        for t, c in captured.get("tiles", {}).items():
            m = re.search(r"R(\d+)C\d+:ECLK_" + ("R" if r else "L") + "$", t)
            if m and 0 <= y - int(m.group(1)) + 1 < 4:
                pre = f"DLLDEL_{names[y - int(m.group(1)) + 1]}."
                return {n[len(pre):]: v for n, v in c.items() if n.startswith(pre)}
        return {}
    prefix = {"OSC": "OSC.", "DTR": "DTR.", "GSR": "GSR.", "JTAGG": "JTAG.", "SEDGA": "SED.", "DDRDLL": "DDRDLL.", "DQSBUF": "DQS.", "DCU": "DCU.", "EXTREF": "EXTREF."}.get(k)
    if prefix is None:
        return {}
    if k == "DDRDLL":	# a corner's own tile type (bitstream.cc): the bel lies in another tile
        want = f"DDRDLL_{'U' if y < 15 else 'L'}{'R' if x > 15 else 'L'}"
        for t, c in captured.get("tiles", {}).items():
            if t.split(":")[-1].startswith(want):
                return {n[len(prefix):]: v for n, v in c.items() if n.startswith(prefix)}
        return {}
    if k in ("DQSBUF", "DCU", "EXTREF"):	# several in a device: at or next to the bel
        for dy, dx in ((0, 0), (-1, 0), (1, 0), (0, 1), (0, -1), (-2, 0)):
            c = at((y + dy, x + dx), prefix)
            if c:
                return c
        return {}
    return anywhere(prefix)


def model_params():
    """the parameters each ECP5_HARD_<kind> of lib/ecp5/hard_sim.v declares: name -> integer?"""
    here = os.path.dirname(os.path.realpath(__file__))
    res = {}
    for m in re.finditer(r"^module ECP5_HARD_(\w+)\b(.*?)^endmodule", open(os.path.join(here, "..", "lib", "ecp5", "hard_sim.v")).read(), re.M | re.S):
        d = res.setdefault(m.group(1), {})
        for p in re.finditer(r"^\s*parameter\s+(integer\s+)?(.*?);", m.group(2), re.M):
            for a in p.group(2).split(","):
                d[a.split("=")[0].strip()] = bool(p.group(1))
    return res


def hard_value(name, value):
    """a setting as a number: words are written MSB first; the PLL's dividers hold value - 1"""
    n = int(value, 2)
    return n + 1 if name.endswith("_DIV") or name == "CLKI_DIV" else n


def find_used(graph, tiles, width):
    """which blocks are in use: settings in the configuration, then what those and the fabric read: an ECLKBRIDGECS or DLLDEL has no setting of its own (nextpnr). The edge clock's
    buffers have no function: their input is joined to their output, for the nodes they lie on"""
    pins = {}
    for n in list(graph.edges_rev) + list(graph.edges_fwd):
        if n.pin is not None:
            pins.setdefault(n.mod_name, set()).add(n)
    settings = {}
    for mod, nodes in pins.items():
        n = next(iter(nodes))
        k = bel_kind(n.name)
        if k:
            c = hard_settings(n.name, n.y, n.x, width)
            if c:
                settings[mod] = c
                used[mod] = k
    # 7:1 gearing: data bits 4 to 6 of IOLOGIC A or C are on the same wires as TXDATA0 to 2, RXDATA1 to 3 of B or D (database: .fixed_conn). ecp_vlog's _filter_data_pin means to pick by mode, but looks the mode up under a wrong
    # name ("IOLOGICAIDDRXN.MODE") and always keeps B's: moved to A here, in 7:1 mode
    for mod, k in used.items():
        if k != "IOLOGIC" or mod[-1] not in "AC":
            continue
        c = settings[mod]
        other = mod[:-1] + {"A": "B", "C": "D"}[mod[-1]]
        n0 = next(iter(pins[mod]))
        for pre, gear, mode, base in (("TXDATA", "ODDRXN.MODE", "ODDR71", 0), ("RXDATA", "IDDRXN.MODE", "IDDR71", 1)):
            if c.get(gear) != mode:
                continue
            for n in list(pins.get(other, ())):
                m = re.fullmatch(pre + r"(\d)", n.pin_name)
                if not m or not base <= int(m.group(1)) <= base + 2:
                    continue
                to = ecp_vlog.Node(y=n0.y, x=n0.x, id=n0.id, pin=ecp_vlog.Ident.from_label(captured["rgraph"], f"{pre}{int(m.group(1)) - base + 4}"))
                for src in list(graph.edges_rev.get(n, ())):
                    graph.add_edge(src, to)
                for dst in list(graph.edges_fwd.get(n, ())):
                    graph.add_edge(to, dst)
                pins[mod].add(to)
    # A DDRDLL's CLK (the vendor flow requires the DQSBUF's edge clock there): nextpnr routes it from BNK_ECLK<i> of a side tile, which Trellis
    # leaves without a source. It is the global of the bank of the nearest pads on that side (the tile's own row may have none)
    rg = captured["rgraph"]
    for mod, k in used.items():
        if k != "DDRDLL":
            continue
        todo, seen = [n for n in pins[mod] if n.pin_name == "CLK"], set()
        while todo:
            w = todo.pop()
            if w in seen:
                continue
            seen.add(w)
            m = re.fullmatch(r"BNK_ECLK(\d)", w.name)
            if m and not graph.edges_rev.get(w):
                side = 0 if w.x < width // 2 else width - 1
                b = next((pio_bank()[(w.y + d, side, p)] for d in sorted(range(-8, 9), key=abs) for p in "ABCD" if (w.y + d, side, p) in pio_bank()), None)
                if b is not None:
                    graph.add_edge(ecp_vlog.Node(x=0, y=0, id=ecp_vlog.Ident.from_label(rg, f"G_BANK{b}ECLK{m.group(1)}")), w)
            todo += graph.edges_rev.get(w, ())
    # the bank's edge clock to each IOLOGIC: another of the connections Project Trellis omits. Wire BNK_ECLK<i> in the pad's tile is the global G_BANK<b>ECLK<i>
    for mod, k in used.items():
        if k != "IOLOGIC":
            continue
        for n in pins[mod]:
            if n.pin_name != "ECLK":
                continue
            todo, seen = [n], set()
            while todo:
                w = todo.pop()
                if w in seen:
                    continue
                seen.add(w)
                m = re.fullmatch(r"BNK_ECLK(\d)", w.name)
                if m and not graph.edges_rev.get(w):
                    b = pio_bank().get((n.y, n.x, mod[-1]))
                    src = ecp_vlog.Node(x=0, y=0, id=ecp_vlog.Ident.from_label(rg, f"G_BANK{b}ECLK{m.group(1)}"))
                    graph.add_edge(src, w)
                todo += graph.edges_rev.get(w, ())
    # a DQS group's lines (DQSG_* in each pad's tile) come from one DQSBUF, in the row the group is named after (iodb): Trellis has them as wires local to the tile, nextpnr does not route them
    for n in list(graph.edges_fwd):
        if n.pin is None and n.name.startswith("DQSG_") and not graph.edges_rev.get(n):
            m = next((m for m in (re.fullmatch(r"[LR]DQS?(\d+)", pio_bank(True).get((n.y, n.x, p)) or "") for p in "ABCD") if m), None)
            src = next((s for s in pins.get(f"R{m.group(1)}C{n.x}_DQSBUF", ()) if s.pin_name == n.name[5:]), None) if m else None
            if src is not None:
                graph.add_edge(src, n)
    # the PLL's reference clock: REFCLK0 and 1 take their input 0 when no bit is set (database: "JREFCLK0_0 -"), and Trellis gives back no arc for a mux setting without bits
    for n in list(graph.edges_fwd):
        m = re.fullmatch(r"REFCLK([01])", n.name) if n.pin is None else None
        if m and not graph.edges_rev.get(n):
            graph.add_edge(ecp_vlog.Node(y=n.y, x=n.x, id=ecp_vlog.Ident.from_label(captured["rgraph"], f"JREFCLK{m.group(1)}_0")), n)
    # the routing graph also has a fixed arc from an ECLKSYNC's input to its output wire: with a stop in use the block is in between
    # a pad's clock input JINCK takes the pad (JPADDI) when no bit is set, its DLLDEL with the arc set: Trellis keeps both sources
    for n in list(graph.edges_rev):
        if n.pin is None and n.name == "JINCK" and any(s.pin is None and s.name == "DLLDEL" for s in graph.edges_rev[n]):
            for s in [s for s in graph.edges_rev[n] if s.pin is None and s.name == "JPADDI"]:
                graph.edges_rev[n].discard(s)
                graph.edges_fwd[s].discard(n)
    for mod, k in used.items():
        if k == "ECLKSYNC":
            for n in pins[mod]:
                if n.pin_name == "ECLKO":
                    for w in graph.edges_fwd.get(n, ()):
                        for x in [x for x in graph.edges_rev[w] if x.pin is None]:
                            graph.edges_rev[w].discard(x)
                            graph.edges_fwd[x].discard(w)
    todo = [n for mod, nodes in pins.items() for n in nodes if mod in used or re.search(r"_(SLICE[A-D]|EBR\d|MULT18_\d|ALU54_\d|PIO[A-D])$", mod) or (bel_kind(n.name) == "DCC")]
    seen = set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        srcs = graph.edges_rev.get(n, ())
        gated = any(s.pin is not None and s.mod_name in used for s in srcs)
		# a block with a function drives this wire: the buffers that share it do nothing
        for s in list(srcs):
            if s.pin is None:
                todo.append(s)
                continue
            if s.pin_name == "ECLKO" and s.mod_name not in used:
                # an edge clock stop on the same line: the buffer shares its wires
                if gated or any(u.startswith(f"R{s.y}C{s.x}_") and re.search(rf"ECLKSYNC{s.name[-1]}(_BK\d+)?$", u) for u in used):
                    continue
                for i in pins.get(s.mod_name, ()):
                    if i.pin_name == "ECLKI":
                        graph.add_edge(i, s)
                        todo.append(i)
            elif bel_kind(s.name) in ("ECLKBRIDGE", "DLLDEL") and s.mod_name not in used:
                used[s.mod_name] = bel_kind(s.name)
                todo.extend(pins[s.mod_name])
            else:
                todo.append(s)
    captured["settings"] = settings


def visible_filter(old):
    def f(node):
        if node.pin is None:
            return False
        if re.search(r"_PIO[A-D]$", node.mod_name):
            if node.pin_name in ("IOLDO", "IOLTO"):
                y, x, p = node.y, node.x, node.mod_name[-1]
                return f"R{y}C{x}_IOLOGIC{p}" in used or f"R{y}C{x}_SIOLOGIC{p}" in used
            return old(node)
        if "ECLKBUF" in node.mod_name or node.pin_name == "IOLDOD":
            return False
        k = bel_kind(node.name)
        if k and k != "DCC":
            return node.mod_name in used
        if k == "DCC" and node.mod_name in used:
            return True
        return old(node)
    return f


_bank = {}


_dqs = {}


def pio_bank(dqs=False):
    if not _bank:
        chip = captured["chip"]
        import database
        with open(os.path.join(database.get_db_subdir(chip.info.family, chip.info.name), "iodb.json")) as f:
            for m in json.load(f).get("pio_metadata", []):
                _bank[(m["row"], m["col"], m["pio"])] = m.get("bank")
                _dqs[(m["row"], m["col"], m["pio"])] = m.get("dqs")
    return _dqs if dqs else _bank


def pad_records(chip_width, cfg_tiles):
    """for each pad in use: its type, what drives its data and enable. Reads all connections, also those ecp_vlog drops"""
    drv, seen = {}, {}
    for comp in captured["graph"].get_components():
        roots = sorted(n for n in comp.get_roots() if ecp_vlog.filter_node(n))
        for n in comp.nodes:
            if n.pin is None or not re.search(r"_PIO[A-D]$", n.mod_name):
                continue
            if n.pin_name in ("I", "T", "IOLDO", "IOLTO"):
                drv.setdefault(n, []).extend(roots)
            seen[n.mod_name] = n
    res = []
    # a pad with no connection at all (an output nothing drives, an input nothing reads) still has its settings: "open"
    named = {m for m in ecp_vlog.Node.mod_name_map if re.fullmatch(r"R\d+C\d+_PIO[A-D]", m)}
    for mod in sorted(set(seen) | named):
        m = re.fullmatch(r"R(\d+)C(\d+)_PIO([A-D])", mod)
        y, x, p = int(m.group(1)), int(m.group(2)), m.group(3)
        pic, pio = at(pic_loc(y, x, p, chip_width), f"PIO{p}."), at(pio_loc(y, x, p, chip_width), f"PIO{p}.")
        name = ecp_vlog.Node.mod_name_map.get(mod, mod)
		# a pad the design does not use: no name from the LPF
        if name == mod or re.fullmatch(r"[A-Z]+\d+", name):
            continue
        r = {"pad": name.lstrip("\\"), "mod": mod, "base": pio.get("BASE_TYPE", pic.get("BASE_TYPE", "")),
             "cfg": {**pio, **pic}}
        iol = f"R{y}C{x}_IOLOGIC{p}" if f"R{y}C{x}_IOLOGIC{p}" in used else f"R{y}C{x}_SIOLOGIC{p}" if f"R{y}C{x}_SIOLOGIC{p}" in used else None
        if iol:
            r["iol"] = iol
            # a tristate gearbox (TSHX2DQA, TSHX2DQSA) drives the pad's enable through IOLTO without TRIMUX_TSREG IOLTO:
            # the vendor flow writes the same bits as nextpnr for it (results/ecp5-coverage.md, tristate gearbox)
            if at(pic_loc(y, x, p, chip_width), f"IOLOGIC{p}.").get("MTDDRX.MODE") == "MTSHX2":
                r["tshx2"] = True
        if mod not in seen:
            r["open"] = True
        for k, v in drv.items():
            if k.mod_name == mod:
                if len(v) > 1:
                    r.setdefault("multi", []).append(k.pin_name)
                elif v:
                    r[k.pin_name] = str(v[0]).lstrip("\\")
        if (y, x, p) in pio_bank():
            r["bank"] = pio_bank()[(y, x, p)]
        res.append(r)
    return res


def main(argv):
    cfg = out = names = None
    if "--names" in argv:
        i = argv.index("--names"); names = argv[i + 1]; del argv[i:i + 2]
    if "--config" in argv:
        i = argv.index("--config"); cfg = read_config(argv[i + 1]); del argv[i:i + 2]
    if "--hard" in argv:
        i = argv.index("--hard"); out = argv[i + 1]; del argv[i:i + 2]
    ecp_vlog.SliceModule.print_instance = slice_instance
    ecp_vlog.EBRModule.print_definition = classmethod(lambda cls: None)	# lib/ecp5/ebr_sim.v instead of the empty one
    ecp_vlog.EBRModule.print_instance = hard_instance("ECP5_EBR")
    ecp_vlog.Module.create_from_node = classmethod(create_from_node)
    if cfg:
        tiles, _, groups = cfg
        alu = sorted({(g, n.split(".")[0]) for g, t in tiles.items() for n, x in t.items() if re.fullmatch(r"ALU54_\d\.MODE", n) and x != "NONE"})
        if alu and not names:
            sys.exit(f"ecp_vlog_run.py: ALU54 in use ({alu[0][0]}), not modelled")
        # ALUs not in use are dropped: the routing graph joins their outputs to the multipliers' outputs. An ALU in use takes
        # over the fabric outputs of the two multipliers that feed it (nextpnr: at x - 3, x - 2, z - 3, z - 2), which reach it on fixed wires
        alus = {}
        for g, bel in alu:	# the group's first tile is 3 columns left of the ALU
            m = re.match(r"MIB_R(\d+)C(\d+):", g)
            y, x, z = int(m.group(1)), int(m.group(2)) + 3, int(bel[-1])
            alus[f"R{y}C{x}_{bel}"] = {f"R{y}C{x - 3}_MULT18_{z - 3}", f"R{y}C{x - 2}_MULT18_{z - 2}"}
        fed = set().union(*alus.values()) if alus else set()
        _filter = ecp_vlog.filter_node
        ecp_vlog.filter_node = lambda node: _filter(node) and not (re.search(r"_ALU54_\d$", node.mod_name) and node.mod_name not in alus) and not (
            node.mod_name in fed and re.fullmatch(r"P\d+|SIGNEDP|RO[AB]\d+", node.pin_name)) and not (
            node.mod_name in alus and re.fullmatch(r"(M?[AB])\d+|SIGNEDI[AB]", node.pin_name))
        _create = ecp_vlog.Module.create_from_node.__func__
        index_config(tiles, groups)
        captured["tiles"] = tiles
        captured["banks"] = {m.group(1): c["BANK.VCCIO"] for t, c in tiles.items() for m in [re.search(r"BANKREF(\d+)", t)] if m and "BANK.VCCIO" in c}
        ecp_vlog.filter_node = visible_filter(ecp_vlog.filter_node)
        def create(cls, node, tiles_by_loc):
            if node.mod_name in used:
                return HardModule(node.name, NO_TILE, {})
            if node.name.startswith("MULT18"):
                return Mult18Module(node.name, tiles_by_loc[node.x, node.y][0], {})
            if node.name.startswith("ALU54"):
                return Alu54Module(node.name, tiles_by_loc[node.x, node.y][0], {})
            return _create(cls, node, tiles_by_loc)
        ecp_vlog.Module.create_from_node = classmethod(create)
    _gcg = ecp_vlog.gen_config_graph
    def gcg(chip, rgraph, tiles_by_loc):	# keep chip and routing graph for the EBR pass
        captured.update(chip=chip, rgraph=rgraph)
        graph = captured["graph"] = _gcg(chip, rgraph, tiles_by_loc)
        captured["width"] = chip.get_max_col() + 1
        if by_loc:
            find_used(graph, None, captured["width"])
			# the IOLOGIC's pins print under their own name: IOLDO and IOLTO exist on the pad too
            ecp_vlog.Node.mod_name_map = {k: v for k, v in ecp_vlog.Node.mod_name_map.items() if "IOLOGIC" not in k}
        # the routing graph runs an input of a multiplier on to its register outputs as fixed wires (A => ROA, SRIA => SROA): these
        # are the input registers' outputs, driven by the multiplier (dsp_sim.v), which leaves SROA => the next one's SRIA, the cascade
        for n in [n for n in graph.edges_rev if re.fullmatch(r"J(RO[ABC]|SRO[AB])\d+_MULT(18|9)", n.name) and n.pin is None]:
            for src in [x for x in graph.edges_rev[n] if x.pin is None]:
                graph.edges_rev[n].discard(src)
                graph.edges_fwd[src].discard(n)
        return graph
    ecp_vlog.gen_config_graph = gcg
    ecp_vlog.main(argv)
    if out:
        write_hard(captured["chip"], captured["rgraph"], cfg, out)
    if names:
        write_names(names)


main(sys.argv[1:])

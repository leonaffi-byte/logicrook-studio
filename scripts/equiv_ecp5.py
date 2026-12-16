#!/usr/bin/env python3
# equiv_ecp5.py <synth.json> <raw.v> <hard.v> <names.json> <routed.json> <top> <out dir> [ignored outputs]   (ECP5 formal
# check, scripts/equiv_ecp5.sh) prepares the Yosys netlist and the decompiled bitstream for Yosys's equiv passes: writes
# <out dir>/gold.json and gate.v with equal port lists, and compares here what the passes cannot see.
#  - Nets: every net of the bitstream (raw.v from tools/ecp_vlog_run.py) is named after the net of nextpnr's routed
#    netlist (--write) that covers the same routing wires, and that name is added to the Yosys netlist's bit. Both sides get
#    the name "n.<net>", so equiv_make pairs them. Names only steer the proof: a wrong name makes it fail.
#  - Hard cells (DP16KD, PDPW16KD, MULT18X18D, ALU54B, TRELLIS_DPR16X4) are cut out on both sides: outputs become
#    module inputs "bb.<cell>.<pin>", the signal each input pin really sees (CIB constants, inversion muxes, defaults of open
#    pins applied) a module output of that name, proven equal. The cell's settings and contents are compared here, netlist
#    against the text configuration (ecp_vlog_run.py's hard.v and .mem files).
#  - Flip-flops: the clock each one sees (after its CLKMUX) becomes a module output "ctl.<Q net>.CLK", since the proof
#    has no notion of clocks, and REGSET, SRMODE, LSRMODE, GSR are compared here. The rest (D, CE, LSR) is proven.
#  - Pads: direction, I/O type and settings against the netlist and the LPF (env ECP5_LPF), the bank's VCCIO. A pad with an output enable or a read-back is cut out: enable and data proven,
#    read-back ("pad.<name>.O") shared. Other blocks (PLL, gearboxes and I/O registers, oscillator, clock dividers, ...: HARD_CELLS, IOL_CELLS) likewise: outputs paired, inputs proven, settings compared.
#  - Every flip-flop, hard cell and distributed RAM bit must have its partner on the other side.
# Pins Yosys leaves undefined (x) are not compared. Prints a summary and any errors; "STATIC ok ..." or "STATIC FAIL ...".
import json, os, re, sys

synth, raw_v, hard_v, names_json, routed, top, out = sys.argv[1:8]
ignored = set(sys.argv[8:])
errors = []
err = lambda msg: errors.append(msg)

# ---- input: the Yosys netlist, nextpnr's routed nets, the decompiled netlist


def mod_of(path, name=None):
    j = json.load(open(path))
    mods = {n: m for n, m in j["modules"].items() if "blackbox" not in m.get("attributes", {})}
    return j, mods, (mods[name] if name else next(iter(mods.values())))


j_gold, mods, gold = mod_of(synth, top)
_, _, rnet = mod_of(routed)
wire2net = {}
for name, ni in rnet["netnames"].items():
    r = ni.get("attributes", {}).get("ROUTING")
    if r:
        for i, tok in enumerate(r.split(";")):
            if i % 3 == 0 and tok:
                m = re.match(r"X(\d+)/Y(\d+)/(.*)", tok)
                # A0_SLICE ..: nextpnr's LUT input permutation pips, not physical: the bitstream's LUT pin wires (A0 ..) count
                if m and not re.fullmatch(r"[A-D][0-7]_SLICE", m.group(3)):
                    wire2net[(int(m.group(1)), int(m.group(2)), m.group(3))] = re.sub(r"\$TRELLIS_IO_(IN|OUT)$", "", name)
bel_of = {n: c["attributes"].get("NEXTPNR_BEL", "") for n, c in rnet["cells"].items()}

name2bit = {}
for name, ni in gold["netnames"].items():
    off = ni.get("offset", 0)
    for i, b in enumerate(ni["bits"]):
        if len(ni["bits"]) == 1:
            name2bit.setdefault(name, b)
        name2bit.setdefault(f"{name}[{i + off}]", b)
names = json.load(open(names_json))
multi, dcc = names.pop("multi-root"), {k.lstrip("\\"): v.lstrip("\\") for k, v in names.pop("dcc").items()}
hcfg, pad_lines, banks_cfg = names.pop("hard", {}), names.pop("pads", []), names.pop("banks", {})
names = {k.lstrip("\\"): v for k, v in names.items()}
if multi:
    err(f"{len(multi)} nets with several drivers in the decompiled netlist, first: {multi[0][:3]}")
text = open(raw_v).read()
slice_def = text[text.index("module ECP5_SLICE("):text.index("module gate_raw(")] if "module ECP5_SLICE(" in text else ""
body = text[text.index("module gate_raw("):]
head, body = body.split(");", 1)
ports_raw = dict((m.group(2).lstrip("\\"), m.group(1)) for m in re.finditer(r"^\s*(input|output|inout) wire (\S+)\s*,?\s*$", head, re.M))
sinks = {m.group(1).lstrip("\\"): m.group(2).lstrip("\\") for m in re.finditer(r"^assign (\S+)\s+=\s+(\S+)\s*;", body, re.M)}
insts = []
inst_re = re.compile(r"^(ECP5_SLICE|ECP5_EBR|ECP5_MULT18|ECP5_ALU54|ECP5_HARD_\w+)\s*(?:#\((.*?)\)\s*)?(\S+)\s*\((.*?)\);", re.M | re.S)
for m in inst_re.finditer(body):
    params = {p.group(1): p.group(2) for p in re.finditer(r"\.(\w+)\(([^()]*)\)", m.group(2) or "")}
    pins = {p.group(1): p.group(2).strip().lstrip("\\") for p in re.finditer(r"\.(\w+)\(\s*(.*?)\s*\)\s*(?:,|$)", m.group(4), re.M)}
    insts.append((m.group(1), m.group(3), params, pins))
hard = {}
for m in re.finditer(r"^defparam (\S+?)\.(\w+) = (.*);$", open(hard_v).read(), re.M):
    v = m.group(3)
    hard.setdefault(m.group(1), {})[m.group(2)] = v.strip('"') if v.startswith('"') else int(v.split("'d")[-1])

# ---- the port list and the names of the bitstream's nets


driven = {b for p in gold["ports"].values() if p["direction"] == "input" for b in p["bits"]}
for c in gold["cells"].values():
    for pin, bits in c["connections"].items():
        if c.get("port_directions", {}).get(pin) == "output":
            driven.update(bits)


def is_x(b):
    return b in ("x", "z") or (isinstance(b, int) and b not in driven)	# undefined in the netlist: a bit nothing drives is x too


port_bits = {}	# scalar port name -> (direction, bit)
for pname, p in gold["ports"].items():
    w, off = len(p["bits"]), gold["netnames"].get(pname, {}).get("offset", 0)
    for i, b in enumerate(p["bits"]):
        port_bits[pname if w == 1 else f"{pname}[{i + off}]"] = (p["direction"], b)
raw_port = {}	# decompiled port name -> scalar port name
for scalar, (d, _) in port_bits.items():
    for cand in (scalar, scalar + "[0]"):	# a 1-bit vector port is "din" in Yosys, "din[0]" in the LPF
        raw_port[cand + ("$O" if d == "input" else "$I")] = scalar
alias, ambiguous = {}, 0
named_bits = {}
for root, wires in names.items():
    nets = {wire2net[(x, y, w)] for x, y, w in wires if (x, y, w) in wire2net}
    cands = [n for n in nets if n in name2bit]
    if len(cands) == 1:
        alias[root] = cands[0]
    elif len(cands) > 1:
        ambiguous += 1
seen_alias = {}
for root, n in list(alias.items()):
    seen_alias.setdefault(n, []).append(root)
for n, roots in seen_alias.items():
    if len(roots) > 1:	# one Yosys name on several nets of the bitstream: no pair
        ambiguous += len(roots)
        for r in roots:
            del alias[r]


def clean(name):
    return "\\" + name + " "


def final(tok):
    """the name of a decompiled net in the gate module"""
    if tok in dcc:	# clock buffers are wires here
        return final(dcc[tok])
    if tok in raw_port:
        return raw_port[tok]
    if tok in alias:
        return "n." + alias[tok]
    return "g." + tok


# ---- what both sides share: gold.json is edited in place, gate.v is written at the end
gports = {}	# new port dict of the gold module
next_bit = max([b for ni in gold["netnames"].values() for b in ni["bits"] if isinstance(b, int)] + [1]) + 1
gold_cells = dict(gold["cells"])
cut_out, cut_in = {}, {}	# gold: output port -> bit, input port -> bit
# the vendor flow's map refuses a DDRDLLA whose CLK is not the net on the ECLK of a DQSBUFM it serves (internal cross-check)
_eclks = {tuple(c["connections"].get("ECLK", [])) for c in gold_cells.values() if c["type"] == "DQSBUFM"}
for _n, _c in gold_cells.items():
    if _c["type"] == "DDRDLLA" and _eclks and tuple(_c["connections"].get("CLK", [])) not in _eclks:
        err(f"DDRDLLA {_n}: its CLK is not the ECLK of a DQSBUFM, which the vendor flow refuses (design rule)")


def new_bit():
    global next_bit
    next_bit += 1
    return next_bit


def gold_not(b):
    if b in ("0", "1"):
        return "1" if b == "0" else "0"
    if is_x(b):
        return b
    y = new_bit()
    driven.add(y)
    gold_cells[f"$not${y}"] = {"hide_name": 1, "type": "$_NOT_", "parameters": {}, "attributes": {},
                               "port_directions": {"A": "input", "Y": "output"}, "connections": {"A": [b], "Y": [y]}}
    return y


def gold_out(name, b):
    if not is_x(b):	# undefined in the netlist: anything goes
        cut_out[name] = b


def plain(v, dflt=""):
    return (str(v) if v is not None else dflt).strip()


def num(v):
    v = plain(v)
    if re.fullmatch(r"[01]+", v) and len(v) > 8:
        return str(int(v, 2))
    return v


gate_out, gate_in = {}, set()	# gate: output port -> Verilog expression, input ports
gate_assign = []
RAM_PINS = [f"RAD{i}" for i in range(4)] + [f"WAD{i}" for i in range(4)] + ["WD", "WRE", "WCK"]
stats = dict(ff=0, ram=0, ebr=0, mult=0, alu=0)

# ---- distributed RAM: one 16x1 RAM per output bit, on the Yosys side from TRELLIS_DPR16X4
gold_ram = {}
for cname, c in list(gold_cells.items()):
    if c["type"] != "TRELLIS_DPR16X4":
        continue
    del gold_cells[cname]
    con, par = c["connections"], c["parameters"]
    init = plain(par.get("INITVAL", "0" * 64))
    if init.startswith("0x"):
        init = bin(int(init, 16))[2:].zfill(64)
    init = init.zfill(64)[::-1]	# index 0 first
    wck = con["WCK"][0] if plain(par.get("WCKMUX", "WCK")) != "INV" else gold_not(con["WCK"][0])
    wre = con["WRE"][0] if plain(par.get("WREMUX", "WRE")) != "INV" else gold_not(con["WRE"][0])
    for i, b in enumerate(con["DO"]):
        gold_ram[b] = dict(cell=cname, bit=i, init=[init[a * 4 + i] for a in range(16)], rad=con["RAD"], wad=con["WAD"], wd=con["DI"][i], wre=wre, wck=wck)
bit2name = {}
for root, n in alias.items():
    bit2name[name2bit[n]] = n

# ---- the bitstream's cells
slices = []
for typ, inst, params, pins in insts:
    if typ != "ECP5_SLICE":
        continue
    slices.append((inst, params, pins))


def word(params, name, default=0xffff):
    v = params.get(name)
    return default if v is None else int(v.split("'b")[1], 2)


def unperm(init):
    """contents of a DPRAM LUT in the order of the RAM's address (nextpnr cells.cc dram_to_comb): LUT address bit 0 is RAD[3], 1 is RAD[1], 2 is RAD[2], 3 is RAD[0]"""
    res = [0] * 16
    for i in range(16):
        a = ((i & 1) << 3) | (i & 2) | (i & 4) | ((i & 8) >> 3)
        res[a] = (init >> i) & 1
    return res


rams_seen = set()
gate_slice_text = []
for inst, params, pins in slices:
    p = dict(pins)
    mode = params.get("MODE", '"LOGIC"').strip('"')
    if mode == "DPRAM":
        wck_inv = params.get("WCKMUX", '"CLK"').strip('"') == "INV"
        wre_inv = params.get("WREMUX", '"WRE"').strip('"') == "INV"
        for k in "01":
            f = pins.get("F" + k)
            if f is None:
                continue
            p.pop("F" + k)
            if "OFX" + k in pins:
                err(f"{inst}: OFX{k} used in a DPRAM slice, not handled")
            name = final(f)
            net = alias.get(f)
            gb = name2bit.get(net) if net else None
            if gb not in gold_ram:
                # an output nothing reads: a 16x4 cell with bits to spare (FXA, FXB, DI are fixed wires every slice has: read only by a wide mux, or a flip-flop here)
                if "Q" + k not in pins and f not in sinks.values() and sum(v == f for _, _, _, q in insts for n, v in q.items() if n not in ("FXA", "FXB", "DI0", "DI1")) == 1:
                    continue
                err(f"{inst}: distributed RAM output F{k} (net {net or f}) has no RAM bit in the netlist")
                continue
            r = gold_ram[gb]
            rams_seen.add(gb)
            stats["ram"] += 1
            bb = f"bb.ram.{net}"
            gate_in.add(bb + ".DO")
            gate_assign.append(f"assign {clean(name)} = {clean(bb + '.DO')};")
            cut_in[bb + ".DO"] = gb
            for i, pin in enumerate(("D", "B", "C", "A")):
                mux = params.get(f"{pin}{k}MUX", f'"{pin}{k}"').strip('"')
                gate_out[f"{bb}.RAD{i}"] = "1'b1" if mux == "1" else clean(final(pins[pin + k])) if pin + k in pins else None
                gold_out(f"{bb}.RAD{i}", r["rad"][i])
            for i in range(4):
                gate_out[f"{bb}.WAD{i}"] = ("wad", inst, i)
                gold_out(f"{bb}.WAD{i}", r["wad"][i])
            gate_out[bb + ".WD"] = ("wd", inst, int(k))
            gold_out(bb + ".WD", r["wd"])
            w = clean(final(pins["WRE"])) if "WRE" in pins else None
            gate_out[bb + ".WRE"] = None if w is None else (("~" + w) if wre_inv else w)
            gold_out(bb + ".WRE", r["wre"])
            w = clean(final(pins["WCK"])) if "WCK" in pins else None
            gate_out[bb + ".WCK"] = None if w is None else (("~" + w) if wck_inv else w)
            gold_out(bb + ".WCK", r["wck"])
            got = unperm(word(params, f"LUT{k}_INITVAL"))
            for a in range(16):
                if r["init"][a] in "01" and int(r["init"][a]) != got[a]:
                    err(f"{r['cell']} bit {r['bit']}: distributed RAM contents differ at address {a}")
                    break
    gate_slice_text.append((inst, params, p, mode))
for gb, r in gold_ram.items():
    if gb not in rams_seen and gb in bit2name:
        err(f"{r['cell']} bit {r['bit']}: not found in the bitstream")
slice_pins = {inst: pins for inst, _, pins in slices}
for k, v in list(gate_out.items()):	# the write side of a RAM bit: pins of its slice, from the RAMW slice
    if isinstance(v, tuple):
        pin = (f"WAD{v[2]}" if v[0] == "wad" else f"WD{v[2]}")
        gate_out[k] = clean(final(slice_pins[v[1]][pin])) if pin in slice_pins[v[1]] else None

hard_pair = {}
for typ, inst, params, pins in insts:
    if typ != "ECP5_SLICE":
        hard_pair[inst] = (typ, pins)
# ---- pads: type and settings against the netlist and the LPF; a pad with an output enable, or read back, is cut out: enable and data proven, read-back shared
def lpf_settings():
    res = {}
    path = os.environ.get("ECP5_LPF")
    if path and os.path.exists(path):
        for m in re.finditer(r'IOBUF\s+PORT\s+"([^"]+)"([^;]*);', open(path).read()):
            res[m.group(1)] = dict(re.findall(r"(\w+)\s*=\s*\"?([\w.]+)\"?", m.group(2)))
    return res


lpf = lpf_settings()
bit_scalar = {b: s for s, (d, b) in port_bits.items()}
pad_rec = {}
for r in pad_lines:
    pad_rec[r["pad"]] = r
    if r["pad"].endswith("[0]"):
        pad_rec.setdefault(r["pad"][:-3], r)
VCCIO = {"LVCMOS33": "3V3", "LVTTL33": "3V3", "LVCMOS25": "2V5", "LVCMOS18": "1V8", "LVCMOS15": "1V5", "LVCMOS12": "1V2", "SSTL18": "1V8", "SSTL15": "1V5", "SSTL135": "1V2", "HSUL12": "1V2",
         "LVDS": "2V5", "BLVDS25": "2V5", "MLVDS25": "2V5", "LVPECL33": "3V3", "LVCMOS33D": "3V3", "LVCMOS25D": "2V5"}
PAD_SETTINGS = ("PULLMODE", "SLEWRATE", "DRIVE", "HYSTERESIS", "CLAMP", "OPENDRAIN", "DIFFRESISTOR", "TERMINATION")
pads_cut = {}
stats["pads"] = 0
bank_io = {}
# a pad in the netlist: a TRELLIS_IO (instances of the I/O buffers), a tristate cell on a port (nextpnr makes the pad from it), or nothing, a port
tbuf = {}
for cname, c in list(gold_cells.items()):
    if c["type"] in ("$_TBUF_", "$tribuf"):
        y = c["connections"]["Y"]
        if len(y) != 1:
            err(f"{cname}: a tristate cell of {len(y)} bits")
        elif y[0] in bit_scalar:
            tbuf[bit_scalar[y[0]]] = (cname, c)
        else:
            err(f"tristate cell {cname} does not drive a port of the design")
tio = {}
for cname, c in list(gold_cells.items()):
    if c["type"] == "TRELLIS_IO":
        scalar = bit_scalar.get(c["connections"].get("B", [None])[0])
        if scalar is None:
            err(f"TRELLIS_IO {cname}: its pad is not a port of the design")
        else:
            tio[scalar] = (cname, c)
for scalar, (pd, pb) in list(port_bits.items()):
    r = pad_rec.get(scalar) or pad_rec.get(scalar + "[0]")
    cell = tio.get(scalar)
    if r is None:
        if cell or (pd != "input" and not is_x(pb)) or scalar in tbuf:
            err(f"pad {scalar}: not found in the bitstream")
        continue
    if not r["base"] and pd == "input":
        continue	# no setting: a dedicated pin (the SerDes reference clock's), or nothing reads it
    if r.get("open") and (scalar in tbuf or (pd != "input" and not is_x(pb))):
        err(f"pad {scalar}: not connected in the bitstream, driven in the netlist")
        continue
    stats["pads"] += 1
    r["seen"] = True
    con, par, att = (cell[1]["connections"], cell[1]["parameters"], cell[1].get("attributes", {})) if cell else ({}, {}, {})
    d = plain(par.get("DIR")) if cell else {"input": "INPUT", "output": "OUTPUT", "inout": "BIDIR"}[pd]
    ls = lpf.get(scalar, lpf.get(scalar + "[0]", {}))
    iotype = ls.get("IO_TYPE", plain(att.get("IO_TYPE"), "LVCMOS33"))
    if r["cfg"].get("BASE_TYPE", r["base"]) != r["base"]:
        err(f"pad {scalar}: type {r['base']} in the PIO tile, {r['cfg']['BASE_TYPE']} in the PIC tile")
    got_dir, _, got_type = r["base"].partition("_")
    if got_type != iotype:
        err(f"pad {scalar}: I/O type {got_type} in the bitstream, {iotype} in the netlist and LPF")
    if got_dir != d and not (scalar in tbuf and got_dir in ("OUTPUT", "BIDIR")):
        err(f"pad {scalar}: direction {got_dir} in the bitstream, {d} in the netlist")
    for k in PAD_SETTINGS:
        v = ls.get(k, plain(att.get(k)) if k in att else None)
        got = r["cfg"].get(k) or r["cfg"].get(k + "_" + {"1V8": "1V8", "1V5": "1V5", "1V2": "1V35"}.get(VCCIO.get(iotype.split("_")[0], ""), ""))
        if v is not None and got is not None and str(v) != got:
            err(f"pad {scalar}: {k} {got} in the bitstream, {v} in the netlist and LPF")
    if got_dir != "INPUT" and "bank" in r:
        bank_io.setdefault(str(r["bank"]), (VCCIO.get(iotype.split("_")[0]), scalar))
    if d == "INPUT":
        continue
    c_ = r["cfg"]
    data = r.get("IOLDO") if any(c_.get(k) == "IOLDO" for k in ("DATAMUX_ODDR", "DATAMUX_OREG", "DATAMUX_MDDR")) else r.get("I")
	# a tristate gearbox (TSHX2DQA, TSHX2DQSA) drives the enable through IOLTO without TRIMUX_TSREG IOLTO: the vendor flow writes the
	# same bits as nextpnr for it (results/ecp5-coverage.md, tristate gearbox)
    tshx2 = hcfg.get(r.get("iol"), {}).get("cfg", {}).get("MTDDRX.MODE") == "MTSHX2"
    en = r.get("IOLTO") if c_.get("TRIMUX_TSREG") == "IOLTO" or tshx2 else r.get("T")
    r["data"], r["en"] = data, en
    if r.get("multi"):
        err(f"pad {scalar}: several drivers on {r['multi']}")
    tb = con.get("T", [None])[0]
    has_t = (tb is not None and not is_x(tb)) or scalar in tbuf
    if en and not has_t:
        err(f"pad {scalar}: an output enable in the bitstream, none in the netlist")
    if not (has_t or pd == "inout" or d == "BIDIR"):
        continue
    # no model of a tristate buffer in Yosys: the pad is cut out
    pads_cut[scalar] = r
    del port_bits[scalar]
    pre = f"pad.{scalar}."
    if scalar in tbuf:
        cname, c = tbuf[scalar]
        del gold_cells[cname]
        ce = c["connections"]
        gold_out(pre + "I", ce["A"][0])
        gold_out(pre + "T", gold_not(ce.get("E", ce.get("EN"))[0]))
        cut_in[pre + "O"] = pb
    else:
        if cell:
            del gold_cells[cell[0]]
            gold_out(pre + "I", con.get("I", ["x"])[0])
            if has_t:
                gold_out(pre + "T", tb)
            o = con.get("O", [None])[0]
            if o is not None:
                cut_in[pre + "O"] = o
        else:
            cut_in[pre + "O"] = pb	# an inout port no tristate cell drives
    gate_out[pre + "I"] = clean(final(data)) if data else None
    gate_out[pre + "T"] = clean(final(en)) if en else None
    for cand in (scalar, scalar + "[0]"):
        raw_port[cand + "$O"] = pre + "O"
    gate_in.add(pre + "O")
for scalar_, r in pad_rec.items():
    if r.get("I") and not r.get("seen") and r["base"].startswith(("OUTPUT", "BIDIR")):
        err(f"pad {r['pad']}: driven in the bitstream, not a pad of the netlist")
for bank, (v, who) in sorted(bank_io.items()):
    got = banks_cfg.get(bank)
    if v and got and got != v:
        err(f"bank {bank}: VCCIO {got} in the bitstream, {who} needs {v}")

# ---- other blocks: outputs paired, inputs proven, settings compared. What nextpnr packs into an IOLOGIC (the cells around one pad) first
def q(n):
    return [f"Q{i}" for i in range(n)]


def gear_in(n):
    return {**{f"Q{i}": f"RXDATA{i}" for i in range(n)}, "SCLK": "CLK", "ECLK": "ECLK", "RST": "LSR", "ALIGNWD": "SLIP"}


def gear_out(n):
    return {**{f"D{i}": f"TXDATA{i}" for i in range(n)}, "SCLK": "CLK", "ECLK": "ECLK", "RST": "LSR", "Q": "IOLDO"}


IOL_CELLS = {	# netlist cell: its pin at the pad, what it connects to there, its pins as the IOLOGIC's, settings nextpnr must have written (pack.cc)
    "IDDRX1F": ("D", "O", {"SCLK": "CLK", "RST": "LSR", "Q0": "RXDATA0", "Q1": "RXDATA1"}, {"MODE": "IDDRX1_ODDRX1"}),
    "ODDRX1F": ("Q", "I", {"SCLK": "CLK", "RST": "LSR", "D0": "TXDATA0", "D1": "TXDATA1", "Q": "IOLDO"}, {"MODE": "IDDRX1_ODDRX1"}),
    "IDDRX2F": ("D", "O", gear_in(4), {"IDDRXN.MODE": "IDDRX2"}),
    "IDDR71B": ("D", "O", gear_in(7), {"IDDRXN.MODE": "IDDR71"}),
    "ODDRX2F": ("Q", "I", gear_out(4), {"ODDRXN.MODE": "ODDRX2"}),
    "ODDR71B": ("Q", "I", gear_out(7), {"ODDRXN.MODE": "ODDR71"}),
    "OSHX2A": ("Q", "I", {"D0": "TXDATA0", "D1": "TXDATA2", "SCLK": "CLK", "ECLK": "ECLK", "RST": "LSR", "Q": "IOLDO"}, {"MODDRX.MODE": "MOSHX2"}),
    "ODDRX2DQA": ("Q", "I", {**gear_out(4), "DQSW270": "DQSW270"}, {"MODDRX.MODE": "MODDRX2"}),
    "ODDRX2DQSB": ("Q", "I", {**gear_out(4), "DQSW": "DQSW"}, {"MODDRX.MODE": "MODDRX2"}),
    "IDDRX2DQA": ("D", "O", {**gear_in(4), "QWL": "INFF", "DQSR90": "DQSR90", **{f"{p}PNTR{i}": f"{p}PNTR{i}" for p in ("RD", "WR") for i in range(3)}}, {"MIDDRX.MODE": "MIDDRX2"}),
    "TSHX2DQA": ("Q", "T", {"T0": "TSDATA0", "T1": "TSDATA1", "SCLK": "CLK", "ECLK": "ECLK", "RST": "LSR", "Q": "IOLTO", "DQSW270": "DQSW270"}, {"MTDDRX.MODE": "MTSHX2"}),
    "TSHX2DQSA": ("Q", "T", {"T0": "TSDATA0", "T1": "TSDATA1", "SCLK": "CLK", "ECLK": "ECLK", "RST": "LSR", "Q": "IOLTO", "DQSW": "DQSW"}, {"MTDDRX.MODE": "MTSHX2"}),
}
HARD_CELLS = {	# netlist cell: kind of block, pin renames, parameter -> setting (only the ones that differ)
    "EHXPLLL": ("PLL", {}), "OSCG": ("OSC", {}), "DTR": ("DTR", {}), "JTAGG": ("JTAGG", {}), "GSR": ("GSR", {}), "SGSR": ("GSR", {}), "SEDGA": ("SEDGA", {}),
    "USRMCLK": ("USRMCLK", {"USRMCLKI": "PADDO", "USRMCLKTS": "PADDT", "USRMCLKO": "PADDI"}), "DCCA": ("DCC", {}), "DCSC": ("DCS", {}), "ECLKSYNCB": ("ECLKSYNC", {}),
    "CLKDIVF": ("CLKDIV", {}), "ECLKBRIDGECS": ("ECLKBRIDGE", {}), "DQSBUFM": ("DQSBUF", {}), "DDRDLLA": ("DDRDLL", {}), "DLLDELD": ("DLLDEL", {}), "EXTREFB": ("EXTREF", {}),
    "PCSCLKDIV": ("PCSCLKDIV", {}), "DCUA": ("DCU", {}),
}
PLL_DEFAULT = {"CLKI_DIV": 1, "CLKFB_DIV": 1, "CLKOP_DIV": 8, "CLKOS_DIV": 8, "CLKOS2_DIV": 8, "CLKOS3_DIV": 8, "CLKOP_CPHASE": 0, "CLKOS_CPHASE": 0, "CLKOS2_CPHASE": 0, "CLKOS3_CPHASE": 0,
               "CLKOP_FPHASE": 0, "CLKOS_FPHASE": 0, "CLKOS2_FPHASE": 0, "CLKOS3_FPHASE": 0, "CLKOP_ENABLE": "ENABLED", "CLKOS_ENABLE": "DISABLED", "CLKOS2_ENABLE": "DISABLED", "CLKOS3_ENABLE": "DISABLED",
               "FEEDBK_PATH": "CLKOP"}
stats["blocks"] = 0
inout_of_bit = {}	# TRELLIS_IO by the net at each of its pins: which pad a cell sits at
for cname, c in gold["cells"].items():
    if c["type"] == "TRELLIS_IO":
        for pin in ("I", "O", "T"):
            b = c["connections"].get(pin, [None])[0]
            if b is not None:
                inout_of_bit.setdefault((pin, b), cname)
hard_seen = {}
IOL_MODE = {"IDDRX2F": "IDDRXN", "IDDR71B": "IDDRXN", "ODDRX2F": "ODDRXN", "ODDR71B": "ODDRXN", "OSHX2A": "MIDDRX_MODDRX", "ODDRX2DQA": "MIDDRX_MODDRX", "ODDRX2DQSB": "MIDDRX_MODDRX",
            "IDDRX2DQA": "MIDDRX_MODDRX", "TSHX2DQA": "MIDDRX_MODDRX", "TSHX2DQSA": "MIDDRX_MODDRX"}	# nextpnr's set_iologic_mode


def block_pins(what, bb, con, pins, ties_, pinmap, done=()):
    """cut one cell out on both sides: <con> its pins (netlist names), <pinmap> netlist pin -> pin of the block in <pins>"""
    dirs = what["port_directions"]
    for pin, bits in con.items():
        if pin in done:
            continue
        for i, b in enumerate(bits):
            name = pin if len(bits) == 1 else f"{pin}[{i}]"
            bel = pinmap.get(name, pinmap.get(pin, name))
            if dirs.get(pin) == "output":
                if not is_x(b):
                    cut_in[bb + name] = b
                if bel in pins:
                    gate_in.add(bb + name)
                    gate_assign.append(f"assign {clean(final(pins[bel]))} = {clean(bb + name)};")
            elif not is_x(b):
                gold_out(bb + name, b)
                if bel in pins:
                    gate_out[bb + name] = clean(final(pins[bel]))
                elif str(ties_.get(bel, "")) in ("0", "1"):
                    gate_out[bb + name] = f"1'b{ties_[bel]}"
                elif b == "0":	# open and tied low: the same to a block with no routing to it. nextpnr leaves these out
                    gate_out[bb + name] = "1'b0"
                else:
                    gate_out[bb + name] = None
    for bel in pins:	# in the bitstream only
        known = {pinmap.get(p, p) for p in con} | {pinmap.get(f"{p}[{i}]", f"{p}[{i}]") for p, bits in con.items() for i in range(len(bits))}
        if bel not in known and "$" not in bel and what.get("strict"):
            pass


def compare_settings(tname, cname, par, cfg_, defaults=None):
    for n, v in sorted(cfg_.items()):
        if n in ("MODE",):
            continue
        key = n.replace(".", "_")
        a = par.get(n, par.get(key, (defaults or {}).get(n)))
        if tname == "SEDGA" and n == "CLK_FREQ":	# parameter SED_CLK_FREQ; nextpnr's default 2.4 (with a warning), "62" written as 62.0
            a = {"62": "62.0"}.get(plain(par.get("SED_CLK_FREQ", "2.4")), plain(par.get("SED_CLK_FREQ", "2.4")))
        if a is None:
            continue
        a = plain(a)
        if re.fullmatch(r"[01]{1,32}", a) and len(a) > 8:
            a = str(int(a, 2))
        b = v
        if a.startswith("0b") and re.fullmatch(r"[01]+", b):	# DCUA, EXTREFB: bit strings
            a, b = str(int(a[2:], 2)), str(int(b, 2))
        pllw = tname == "EHXPLLL" and n.endswith(("_DIV", "_CPHASE", "_FPHASE"))	# only the PLL's dividers hold value - 1
        if re.fullmatch(r"\d+", a) and re.fullmatch(r"[01]+", b) and not pllw and n != "DIV":
            b = str(int(b, 2))
        if re.fullmatch(r"[01]+", b) and (pllw or n == "DIV"):
            b = int(b, 2)
            b = str(b + 1 if pllw and n.endswith("_DIV") else b)
        if (tname == "DQSBUFM" and n.endswith("_DEL_VAL") and plain(par.get(n.replace("_VAL", "_ADJ"))) == "MINUS") or \
                (tname == "DLLDELD" and n == "DEL_VAL" and plain(par.get("DEL_ADJ", "PLUS")) == "MINUS"):
            a = str((256 - int(a)) % 256)	# nextpnr writes the value in two's complement (bitstream.cc)
        if tname == "OSCG" and n == "DIV" and a == "128":
            a = "127"	# nextpnr writes 127 for both
        if a.upper().strip() != str(b).upper().strip():
            err(f"{tname} {cname}: {n} {a} in the netlist, {b} in the bitstream")


for cname, c in list(gold_cells.items()):
    t = c["type"]
    ioff = t == "TRELLIS_FF" and c.get("attributes", {}).get("syn_useioff") is not None
    if t in IOL_CELLS or ioff or t in ("DELAYG", "DELAYF"):
		# the pad: from the cell's own pad pin
        con = c["connections"]
        q_, di = con.get("Q", [None])[0], con.get("DI", [None])[0]
        if ioff:
            at_pad = {"input": [di], "output": [q_]}.get(plain(c.get("attributes", {}).get("ioff_dir")), [di, q_])
        elif t in ("DELAYG", "DELAYF"):
            at_pad = [con.get("A", [None])[0], con.get("Z", [None])[0]]
        else:
            at_pad = [con.get(IOL_CELLS[t][0], [None])[0]]
        rec = None
        for b_ in list(at_pad):	# through a delay on the way to or from the pad
            for dn, dc in gold_cells.items():
                if dc["type"] in ("DELAYG", "DELAYF") and t not in ("DELAYG", "DELAYF"):
                    for x_, y_ in (("A", "Z"), ("Z", "A")):
                        if dc["connections"].get(x_, [None])[0] == b_:
                            at_pad.append(dc["connections"].get(y_, [None])[0])
        for b_ in at_pad:
            for scalar in [bit_scalar.get(b_)] + [bit_scalar.get(gold["cells"][cn]["connections"].get("B", [None])[0]) for cn in [inout_of_bit.get((side, b_)) for side in "OIT"] if cn]:
                if scalar and not rec:
                    rec = pad_rec.get(scalar) or pad_rec.get(scalar + "[0]")
        inst = rec.get("iol") if rec else None
        if not inst:
            if ioff:
                continue	# not packed into the I/O cell: an ordinary flip-flop below
            err(f"{t} {cname}: no IOLOGIC at its pad ({rec['pad'] if rec else None})")
            continue
        h = hcfg.get(inst)
        if h is None:
            err(f"{t} {cname}: no IOLOGIC {inst} in the bitstream")
            continue
        del gold_cells[cname]
        hard_seen[inst] = cname
        stats["blocks"] += 1
        pins = hard_pair.get(inst, (None, {}))[1]
        cfg_ = h["cfg"]
        bb = f"bb.{cname}."
        what = dict(port_directions=c.get("port_directions", {}))
        if ioff:
            par = c["parameters"]
            direction = plain(c.get("attributes", {}).get("ioff_dir"))
            into = direction == "input" if direction else inout_of_bit.get(("O", di)) is not None or port_bits.get(bit_scalar.get(di), ("",))[0] == "input"
            tri = inout_of_bit.get(("T", q_)) is not None
            what["port_directions"] = {"Q": "output", "CLK": "input", "LSR": "input", "CE": "input", "DI": "input"}
            if into:
                pm = {"Q": "INFF", "CLK": "CLK", "LSR": "LSR", "CE": "CE", "DI": "PADDI"}
                exp = {"FF.INREGMODE": "FF", "FF.REGSET": plain(par.get("REGSET"), "RESET")}
                muxes = ("CLKIMUX", "CEIMUX", "LSRIMUX")
            else:
                pm = {"Q": "IOLTO" if tri else "IOLDO", "CLK": "CLK", "LSR": "LSR", "CE": "CE", "DI": "TSDATA0" if tri else "TXDATA0"}
                exp = {("TSREG.OUTREGMODE" if tri else "OUTREG.OUTREGMODE"): "FF", ("TSREG.REGSET" if tri else "OUTREG.REGSET"): plain(par.get("REGSET"), "RESET")}
                muxes = ("CLKOMUX", "CEOMUX", "LSROMUX")
            exp["SRMODE"] = plain(par.get("SRMODE"), "ASYNC")
            exp["GSR"] = plain(par.get("GSR"), "DISABLED")
            exp["MODE"] = "IREG_OREG"
            if plain(par.get("CLKMUX"), "CLK") == "INV" and cfg_.get(muxes[0]) != "INV":
                err(f"I/O flip-flop {cname}: CLKMUX INV in the netlist, {muxes[0]} {cfg_.get(muxes[0])} in the bitstream")
            if plain(par.get("CLKMUX"), "CLK") != "INV" and cfg_.get(muxes[0]) == "INV":
                err(f"I/O flip-flop {cname}: {muxes[0]} INV in the bitstream, not in the netlist")
            con = {k: v for k, v in con.items() if k in pm}
            if plain(par.get("CEMUX"), "1") in ("1",):
                con.pop("CE", None)
                if cfg_.get(muxes[1]) != "1":
                    err(f"I/O flip-flop {cname}: no clock enable in the netlist, {muxes[1]} {cfg_.get(muxes[1])} in the bitstream")
            elif plain(par.get("CEMUX"), "CE") != cfg_.get("CEMUX", "CE"):
                err(f"I/O flip-flop {cname}: CEMUX {par.get('CEMUX')} in the netlist, {cfg_.get('CEMUX')} in the bitstream")
            elif cfg_.get(muxes[1]) != "CEMUX":
                err(f"I/O flip-flop {cname}: a clock enable in the netlist, {muxes[1]} {cfg_.get(muxes[1])} in the bitstream")
            lsr_b = con.get("LSR", ["0"])[0]
            if lsr_b == "0" and plain(par.get("LSRMUX"), "LSR") == "LSR":
                con.pop("LSR", None)
                if cfg_.get(muxes[2], "0") != "0":
                    err(f"I/O flip-flop {cname}: no reset in the netlist, {muxes[2]} {cfg_.get(muxes[2])} in the bitstream")
            elif plain(par.get("LSRMUX"), "LSR") != cfg_.get("LSRMUX", "LSR"):
                err(f"I/O flip-flop {cname}: LSRMUX {par.get('LSRMUX')} in the netlist, {cfg_.get('LSRMUX')} in the bitstream")
            elif cfg_.get(muxes[2]) != "LSRMUX":
                err(f"I/O flip-flop {cname}: a reset in the netlist, {muxes[2]} {cfg_.get(muxes[2])} in the bitstream")
            for k, v in exp.items():
                if cfg_.get(k) != v:
                    err(f"I/O flip-flop {cname}: {k} {v} in the netlist, {cfg_.get(k)} in the bitstream")
            block_pins(what, bb, con, pins, h.get("ties", {}), pm)
        elif t in ("DELAYG", "DELAYF"):
            par = c["parameters"]
            z_ = con.get("Z", [None])[0]
            a_ = con.get("A", [None])[0]
            is_out = not (inout_of_bit.get(("O", a_)) is not None or port_bits.get(bit_scalar.get(a_), ("",))[0] == "input")
			# what feeds an output delay from a gearbox is inside the IOLOGIC
            pm = {"LOADN": "LOADN", "MOVE": "MOVE", "DIRECTION": "DIRECTION", "CFLAG": "CFLAG"}
            if is_out:
                pm.update(A="TXDATA0", Z="IOLDO")
                if cfg_.get("DELAY.OUTDEL") != "ENABLED":
                    err(f"{t} {cname}: an output delay, DELAY.OUTDEL {cfg_.get('DELAY.OUTDEL')} in the bitstream")
            else:
                pm.update(A="PADDI", Z="INDD")
            values = {"USER_DEFINED": None, "DQS_ALIGNED_X2": 6, "DQS_CMD_CLK": 9, "ECLK_ALIGNED": 21, "ECLK_CENTERED": 11, "ECLKBRIDGE_ALIGNED": 39, "ECLKBRIDGE_CENTERED": 29, "SCLK_ALIGNED": 50, "SCLK_CENTERED": 39, "SCLK_ZEROHOLD": 59}
            mode = plain(par.get("DEL_MODE"), "USER_DEFINED")
            want = values.get(mode) if mode != "USER_DEFINED" else int(num(par.get("DEL_VALUE", "0")) or 0)
            got = cfg_.get("DELAY.DEL_VALUE", "0000000")
            if want is not None and int(got, 2) != want:
                err(f"{t} {cname}: delay {want} in the netlist, {int(got, 2)} in the bitstream")
            # no delay in the proof: the cell is a wire on the netlist side (lib/ecp5/formal_cells.v), on the bitstream side INDD is the pad; an output delay is the data's own wire (DATAMUX stays PADDO, nextpnr)
            gold_cells[cname] = dict(c, connections={k: v for k, v in con.items() if k in ("A", "Z")})
            if not is_out and "INDD" in pins:
                if "PADDI" in pins:
                    gate_assign.append(f"assign {clean(final(pins['INDD']))} = {clean(final(pins['PADDI']))};")
                else:
                    err(f"{t} {cname}: the delayed input is used, the IOLOGIC does not see the pad")
            block_pins(what, bb, {k: v for k, v in con.items() if k in ("LOADN", "MOVE", "DIRECTION", "CFLAG")}, pins, h.get("ties", {}), pm)
        else:
            _, _, pm, exp = IOL_CELLS[t]
            side = "I" if IOL_CELLS[t][1] == "O" else "O"	# nextpnr's set_iologic_sclk, set_iologic_lsr: the side's mux is on if the pin is connected
            has = lambda p_: bool(con.get(p_)) and not is_x(con[p_][0])
            own = {f"CLK{side}MUX": "CLK" if has("SCLK") else "0", f"LSR{side}MUX": "LSRMUX" if has("RST") else "0"}
            for k, v in ({**exp, **own, "MODE": IOL_MODE[t]} if t in IOL_MODE else {**exp, **own}).items():
                if cfg_.get(k) != v:
                    err(f"{t} {cname}: {k} {v} expected, {cfg_.get(k)} in the bitstream")
            g_ = plain(c["parameters"].get("GSR"), "DISABLED")
            if cfg_.get("GSR", "DISABLED") != g_:
                err(f"{t} {cname}: GSR {g_} in the netlist, {cfg_.get('GSR')} in the bitstream")
            pm2 = dict(pm)
            pin = IOL_CELLS[t][0]
            if IOL_CELLS[t][1] == "O":
                pm2[pin] = "PADDI"
            block_pins(what, bb, con, pins, h.get("ties", {}), pm2)
for cname, c in list(gold_cells.items()):
    t = c["type"]
    if t not in HARD_CELLS:
        continue
    kind, pm = HARD_CELLS[t]
    m = re.fullmatch(r"X(\d+)/Y(\d+)/(\w+)", bel_of.get(cname, ""))
    inst = f"R{m.group(2)}C{m.group(1)}_{m.group(3)}" if m else None
    h = hcfg.get(inst)
    if h is None and t in ("DCCA", "ECLKSYNCB"):
        err(f"{t} {cname}: nothing at {inst} in the bitstream: its enable or stop pin does nothing")	# the proof has it as a wire (lib/ecp5/formal_cells.v)
        continue
    if h is None or h["kind"] != kind:
        err(f"{t} {cname}: nothing at {inst} in the bitstream")
        continue
    del gold_cells[cname]
    hard_seen[inst] = cname
    stats["blocks"] += 1
    pins = hard_pair.get(inst, (None, {}))[1]
    compare_settings(t, cname, {**c["parameters"], **c.get("attributes", {})}, h["cfg"], {"EHXPLLL": PLL_DEFAULT, "GSR": {"GSRMODE": "ACTIVE_LOW", "SYNCMODE": "ASYNC"}, "SGSR": {"GSRMODE": "ACTIVE_LOW", "SYNCMODE": "SYNC"}, "DLLDELD": {"DEL_ADJ": "PLUS", "DEL_VAL": 0}, "SEDGA": {"CHECKALWAYS": "DISABLED"}}.get(t))
    block_pins(dict(port_directions=c.get("port_directions", {})), f"bb.{cname}.", c["connections"], pins, h.get("ties", {}), pm, ("REFCLKP", "REFCLKN") if t == "EXTREFB" else ())
for inst, h in hcfg.items():
    if inst not in hard_seen and h["kind"] not in ("DCC", "ECLKSYNC"):
        err(f"{h['kind']} {inst}: in the bitstream, not in the netlist")
    elif inst not in hard_seen:
        err(f"{h['kind']} {inst}: a gated clock in the bitstream, not in the netlist")

# ---- flip-flops
gold_ff = {}
for cname, c in gold_cells.items():
    if c["type"] == "TRELLIS_FF":
        gold_ff[c["connections"]["Q"][0]] = (cname, c)
ff_seen = set()
for inst, params, p, mode in gate_slice_text:
    for k in "01":
        q = p.get("Q" + k)
        if q is None:
            continue
        net = alias.get(q)
        gb = name2bit.get(net) if net else None
        if gb not in gold_ff:
            err(f"{inst}: flip-flop Q{k} (net {net or q}) has no flip-flop in the netlist")
            continue
        ff_seen.add(gb)
        stats["ff"] += 1
        cname, c = gold_ff[gb]
        par = c["parameters"]
        lsr_used = c["connections"].get("LSR", ["0"])[0] != "0" or plain(par.get("LSRMUX"), "LSR") != "LSR"
        g = lambda n, d: params.get(n, f'"{d}"').strip('"')
        checks = [("REGSET", plain(par.get("REGSET"), "RESET"), g(f"REG{k}_REGSET", "SET")),
                  ("GSR", plain(par.get("GSR"), "ENABLED"), g("GSR", "ENABLED")),
                  ("LSRMODE", plain(par.get("LSRMODE"), "LSR"), g(f"REG{k}_LSRMODE", "LSR"))]
        if lsr_used:
            checks.append(("SRMODE", plain(par.get("SRMODE"), "LSR_OVER_CE"), g("SRMODE", "LSR_OVER_CE")))
        for what, a, b in checks:
            if a != b:
                err(f"flip-flop {cname}: {what} {a} in the netlist, {b} in the bitstream")
        port = f"ctl.{net}.CLK"
        clk = p.get("CLK")
        w = clean(final(clk)) if clk else None
        gate_out[port] = None if w is None else (("~" + w) if g("CLKMUX", "CLK") == "INV" else w)
        b = c["connections"]["CLK"][0]
        gold_out(port, gold_not(b) if plain(par.get("CLKMUX"), "CLK") == "INV" else b)
for gb, (cname, c) in gold_ff.items():
    if gb not in ff_seen and gb in bit2name:
        err(f"flip-flop {cname}: not found in the bitstream")
    elif gb not in ff_seen:	# nextpnr has no routed net for it: its output must be unused
        q = next((n for n, x in name2bit.items() if x == gb), "?")
        err(f"flip-flop {cname}: its output net {q} has no routing")

# ---- hard cells: pin lists, the value an open pin has, settings to compare
EBR_IN = ([f"DI{p}{i}" for p in "AB" for i in range(18)] + [f"AD{p}{i}" for p in "AB" for i in range(14)] +
          [f"{s}{p}" for p in "AB" for s in ("CE", "OCE", "CLK", "WE", "RST")] + [f"CS{p}{i}" for p in "AB" for i in range(3)])
EBR_OUT = [f"DO{p}{i}" for p in "AB" for i in range(18)]
DSP_IN = ([f"{p}{i}" for p in "ABC" for i in range(18)] + ["SIGNEDA", "SIGNEDB", "SOURCEA", "SOURCEB"] +
          [f"{s}{i}" for s in ("CE", "CLK", "RST") for i in range(4)] + [f"SRI{p}{i}" for p in "AB" for i in range(18)])
DSP_OUT = ([f"P{i}" for i in range(36)] + [f"RO{p}{i}" for p in "ABC" for i in range(18)] +
           [f"SRO{p}{i}" for p in "AB" for i in range(18)] + ["SIGNEDP"])
ALU_IN = ([f"{p}{i}" for p, n in (("A", 36), ("B", 36), ("MA", 36), ("MB", 36), ("C", 54), ("CFB", 54), ("CIN", 54)) for i in range(n)] +
          [f"OP{i}" for i in range(11)] + ["SIGNEDIA", "SIGNEDIB", "SIGNEDCIN"] + [f"{s}{i}" for s in ("CE", "CLK", "RST") for i in range(4)])
ALU_OUT = ([f"R{i}" for i in range(54)] + [f"CO{i}" for i in range(54)] +
           ["EQZ", "EQZM", "EQOM", "EQPAT", "EQPATB", "OVER", "UNDER", "OVERUNDER", "SIGNEDR"])
PDP_RENAME = {}
for i in range(4):
    PDP_RENAME[f"BE{i}"] = f"ADA{i}"
for i in range(9):
    PDP_RENAME[f"ADW{i}"] = f"ADA{i + 5}"
for i in range(14):
    PDP_RENAME[f"ADR{i}"] = f"ADB{i}"
for i in range(3):
    PDP_RENAME[f"CSW{i}"] = f"CSA{i}"
    PDP_RENAME[f"CSR{i}"] = f"CSB{i}"
for i in range(18):
    PDP_RENAME[f"DI{i}"] = f"DIA{i}"
    PDP_RENAME[f"DI{i + 18}"] = f"DIB{i}"
    PDP_RENAME[f"DO{i + 18}"] = f"DOA{i}"	# a PDPW16KD instance, as nextpnr and the vendor flow connect it (results/ecp5-coverage.md, x36 block RAM)
    PDP_RENAME[f"DO{i}"] = f"DOB{i}"
PDP_RENAME.update(CLKW="CLKA", CLKR="CLKB", CEW="CEA", CER="CEB", OCER="OCEB")


def default_pin(pin):
    return "1" if re.match(r"O?CE[AB]$", pin) else "0"


def mux_expr(v, mux):
    """gate side: the expression of value v (Verilog) through an inversion mux"""
    if mux == "1":
        return "1'b1"
    if mux == "0":
        return "1'b0"
    if mux == "INV":
        return None if v is None else {"1'b1": "1'b0", "1'b0": "1'b1"}.get(v, "~" + v)
    return v


def gate_pin(pins, h, order, pin, tie=True):
    i = order.index(pin)
    if tie and (h.get("TIE_MASK", 0) >> i) & 1:
        return "1'b1" if (h.get("TIE_VAL", 0) >> i) & 1 else "1'b0"
    return clean(final(pins[pin])) if pin in pins else None


def conn_gold(c, pin):
    v = c["connections"].get(pin)
    return v[0] if v else None


mult_driver = {}
for cname, c in gold["cells"].items():
    if c["type"] == "MULT18X18D":
        for pin, bits in c["connections"].items():
            if pin in DSP_OUT:
                mult_driver[bits[0]] = (cname, pin)
pairs_seen = set()
for cname, c in list(gold_cells.items()):
    t = c["type"]
    if t not in ("DP16KD", "PDPW16KD", "MULT18X18D", "ALU54B"):
        continue
    del gold_cells[cname]
    bel = bel_of.get(cname, "")
    m = re.fullmatch(r"X(\d+)/Y(\d+)/(\w+)", bel)
    if not m:
        err(f"{t} {cname}: no location in the routed netlist")
        continue
    inst = f"R{m.group(2)}C{m.group(1)}_{m.group(3)}"
    gtyp, pins = hard_pair.get(inst, (None, {}))
    h = hard.get(inst)
    if h is None:
        err(f"{t} {cname}: nothing at {inst} in the bitstream")
        continue
    pairs_seen.add(inst)
    bb = f"bb.{cname}."
    par, con = dict(c["parameters"]), dict(c["connections"])
    if t == "PDPW16KD":	# as nextpnr's packer turns it into the EBR's own pins
        con = {PDP_RENAME.get(k, k): v for k, v in con.items()}
        if "RST" in con:
            con["RSTA"] = con["RSTB"] = con.pop("RST")
        for a, b in (("CLKW", "CLKA"), ("CLKR", "CLKB"), ("CSDECODE_W", "CSDECODE_A"), ("CSDECODE_R", "CSDECODE_B"), ("DATA_WIDTH_R", "DATA_WIDTH_B")):
            if a in par:
                par[b] = par.pop(a)
        par["DATA_WIDTH_A"] = "36"
        par["REGMODE_A"] = par["REGMODE_B"] = plain(par.get("REGMODE"), "NOREG")
    if t in ("DP16KD", "PDPW16KD"):
        stats["ebr"] += 1
        pdp = num(par.get("DATA_WIDTH_A", "18")) == "36"
        cmp_ = [("MODE", "PDPW16KD" if pdp else "DP16KD", h["MODE"])]
        if pdp:
            cmp_.append(("DATA_WIDTH_B", num(par.get("DATA_WIDTH_B", "36")), h["DATA_WIDTH_R"]))
        else:
            cmp_ += [(n, num(par.get(n, "18")), h[n]) for n in ("DATA_WIDTH_A", "DATA_WIDTH_B")]
            cmp_ += [(n, plain(par.get(n), "NORMAL"), h[n]) for n in ("WRITEMODE_A", "WRITEMODE_B")]
        cmp_ += [(n, plain(par.get(n), "NOREG"), h[n]) for n in ("REGMODE_A", "REGMODE_B")]
        cmp_.append(("RESETMODE", plain(par.get("RESETMODE"), "SYNC"), h["RESETMODE"]))
        for n, a, b in cmp_:
            if a != b.strip():
                err(f"{t} {cname}: {n} {a} in the netlist, {b} in the bitstream")
        # contents: 16 18-bit words with 2 bits of padding per INITVAL, as nextpnr's bitstream.cc
        mem = [int(x, 16) for x in open(h["INITFILE"]).read().split()]
        bad = None
        for i in range(0x40):
            v = plain(par.get("INITVAL_%02X" % i), "0" * 320)
            if v.startswith("0x"):
                v = bin(int(v, 16))[2:]
            v = v.zfill(320)[::-1]
            for q in range(16):
                for k in range(18):
                    if v[20 * q + k] in "01" and int(v[20 * q + k]) != (mem[i * 32 + q * 2 + k // 9] >> (k % 9)) & 1:
                        bad = bad or (i * 32 + q * 2 + k // 9)
        if bad is not None:
            err(f"{t} {cname}: contents differ at 9-bit word {bad}")
        skip = {"WEA", "WEB", "ADA4"} if pdp else set()	# no function in PDP mode (nextpnr ties nothing there)
        for pin in EBR_IN:
            if pin in skip:
                continue
            gv = conn_gold({"connections": con}, pin)
            gv = default_pin(pin) if gv is None else gv
            tv = gate_pin(pins, h, EBR_IN, pin)
            if pin.startswith("CS"):	# in: match of the chip select bit with its decode
                port = pin[:3]
                bit = int(pin[3])
                dec = plain(par.get("CSDECODE_" + port[2]), "0b000")
                dec = int(dec[2:], 2) if dec.startswith("0b") else int(dec, 2)
                if plain(par.get(pin + "MUX"), pin) == "INV":
                    dec ^= 1 << bit
                gold_out(bb + pin, gv if (dec >> bit) & 1 else gold_not(gv))
                gate_out[bb + pin] = tv if (h["CSDECODE_" + port[2]] >> bit) & 1 else mux_expr(tv, "INV")
            elif re.match(r"(CLK|WE|RST|CE|OCE)[AB]$", pin):
                gold_out(bb + pin, gold_not(gv) if plain(par.get(pin + "MUX"), pin) == "INV" else gv)
                gate_out[bb + pin] = mux_expr(tv, str(h.get(pin + "MUX", pin)))
            else:
                mux = plain(par.get(pin + "MUX"), pin)
                gold_out(bb + pin, mux if mux in ("0", "1") else gv)
                gate_out[bb + pin] = tv
        outs = EBR_OUT
    elif t == "MULT18X18D":
        stats["mult"] += 1
        for n, d in (("SOURCEB_MODE", "B_SHIFT"), ("RESETMODE", "SYNC"), ("GSR", "ENABLED"), ("CLK0_DIV", "ENABLED"), ("CLK1_DIV", "ENABLED"),
                     ("CLK2_DIV", "ENABLED"), ("CLK3_DIV", "ENABLED")):
            a, b = plain(par.get(n), d), str(h[n]).strip()
            if a != b:
                err(f"{t} {cname}: {n} {a} in the netlist, {b} in the bitstream")
        for r in ("INPUTA", "INPUTB", "INPUTC", "PIPELINE", "OUTPUT"):	# nextpnr does not write all of these: anything it drops shows here
            clk = plain(par.get(f"REG_{r}_CLK"), "NONE")
            for k, d, b in (("CLK", "NONE", h[f"REG_{r}_CLK"]), ("CE", "CE0", h[f"REG_{r}_CE"]), ("RST", "RST0", h[f"REG_{r}_RST"])):
                a = plain(par.get(f"REG_{r}_{k}"), d)
                if a != b.strip() and (k == "CLK" or clk != "NONE"):
                    err(f"{t} {cname}: REG_{r}_{k} {a} in the netlist, {b} in the bitstream")
        if plain(par.get("MULT_BYPASS"), "DISABLED") != "DISABLED" or plain(par.get("CAS_MATCH_REG"), "FALSE") != "FALSE" or plain(par.get("HIGHSPEED_CLK"), "NONE") != "NONE":
            err(f"{t} {cname}: MULT_BYPASS, CAS_MATCH_REG or HIGHSPEED_CLK set: nextpnr writes none of them")
        # a clock, clock enable or reset no register uses has no function, and nextpnr leaves it out of the bitstream
        active = [r for r in ("INPUTA", "INPUTB", "INPUTC", "PIPELINE", "OUTPUT") if str(h[f"REG_{r}_CLK"]).strip() != "NONE"]
        ctl_used = {str(h[f"REG_{r}_{k}"]).strip() for r in active for k in ("CLK", "CE", "RST")}
        for pin in DSP_IN:
            if re.fullmatch(r"(CLK|CE|RST)\d", pin) and pin not in ctl_used:
                continue
            gv = conn_gold({"connections": con}, pin)
            tv = gate_pin(pins, h, DSP_IN, pin)
            if gv is None and tv is None:
                continue
            if gv is None and pin.startswith("SRI"):	# open in the netlist: the fixed wire from the neighbour's SRO, read only with SOURCEA / B set
                if conn_gold({"connections": con}, "SOURCE" + pin[3]) not in (None, "0"):
                    err(f"{t} {cname}: SOURCE{pin[3]} may be set, with {pin} open")
                continue
            gv = "0" if gv is None else gv
            mux = plain(par.get(pin + "MUX"), pin)
            gold_out(bb + pin, mux if mux in ("0", "1") else gv)
            gate_out[bb + pin] = tv
        outs = DSP_OUT
    else:
        stats["alu"] += 1
        for n, b in sorted(h.items()):
            if n in ("MODE", "TIE_MASK", "TIE_VAL"):
                continue
            d = "NONE" if n.endswith("_CLK") else "CE0" if n.endswith("_CE") else "RST0" if n.endswith("_RST") else "SYNC" if n == "RESETMODE" else                 "ENABLED" if n in ("GSR",) or n.endswith("_DIV") else "STATIC" if n.endswith("_SOURCE") else "DISABLED" if n in ("LEGACY", "FORCE_ZERO_BARREL_SHIFT") else "0x0"
            a, b = plain(par.get(n), d), str(b).strip()
            same = a == b
            if a.startswith("0x") and re.fullmatch(r"[01]+", b):
                same = int(a, 16) == int(b, 2)
            if not same:
                err(f"{t} {cname}: {n} {a} in the netlist, {b} in the bitstream")
        # the two multipliers reach the ALU on fixed wires: where nextpnr's packer must have put them, and which pins it joined
        x, y, z = int(m.group(1)), int(m.group(2)), int(m.group(3)[-1])
        ma, mb = conn_gold(c, "MA0"), conn_gold(c, "MB0")
        for pre, off, first in (("MA", 3, ma), ("MB", 2, mb)):
            d = mult_driver.get(first, (None, None))[0]
            if bel_of.get(d) != f"X{x - off}/Y{y}/MULT18_{z - off}":
                err(f"ALU54B {cname}: {pre} driven by {d} at {bel_of.get(d)}, expected MULT18_{z - off} at X{x - off}/Y{y}")
            for i in range(36):
                if mult_driver.get(conn_gold(c, f"{pre}{i}")) != (d, f"P{i}"):
                    err(f"ALU54B {cname}: {pre}{i} is not {d}.P{i}")
                ab = "A" if pre == "MA" else "B"
                ro = f"ROA{i}" if i < 18 else f"ROB{i - 18}"
                if mult_driver.get(conn_gold(c, f"{ab}{i}")) != (d, ro):
                    err(f"ALU54B {cname}: {ab}{i} is not {d}.{ro}")
            if mult_driver.get(conn_gold(c, "SIGNEDI" + ("A" if pre == "MA" else "B"))) != (d, "SIGNEDP"):
                err(f"ALU54B {cname}: SIGNEDI{pre[1]} is not {d}.SIGNEDP")
        # a clock, clock enable or reset no register of the ALU uses: the wire is the DSP tile's and the multipliers' (as for them above). Was: 6 unproven on tests/ecp5_models/alu.v,
        # CLK0 and CE0 here, and through them the design's clock, which the proof then took as the netlist's constant
        regs = [n[:-4] for n, v in h.items() if n.endswith("_CLK") and str(v).strip() != "NONE"]
        ctl_used = {str(h.get(f"{r}_{k}", "")).strip() for r in regs for k in ("CLK", "CE", "RST")}
        for pin in ALU_IN:
            if re.fullmatch(r"(M?[AB])\d+|SIGNEDI[AB]", pin):
                continue
            if re.fullmatch(r"(CLK|CE|RST)\d", pin) and pin not in ctl_used and conn_gold({"connections": con}, pin) in (None, "0", "x"):
                continue
            gv = conn_gold({"connections": con}, pin)
            tv = gate_pin(pins, h, ALU_IN, pin)
            if gv is None and tv is None or (is_x(gv) and tv is None):
                continue
            gv = "0" if gv is None else gv
            gold_out(bb + pin, gv)
            gate_out[bb + pin] = tv
        outs = ALU_OUT
    for pin in outs:
        b = con.get(pin)
        if b:
            cut_in[bb + pin] = b[0]
        if pin in pins:
            gate_in.add(bb + pin)
            gate_assign.append(f"assign {clean(final(pins[pin]))} = {clean(bb + pin)};")
for inst, (typ, pins) in hard_pair.items():
    if typ.startswith("ECP5_HARD_"):
        continue
    if inst not in pairs_seen and inst in hard and hard[inst].get("MODE", "NONE") != "NONE":
        err(f"{typ} {inst}: in the bitstream, not in the netlist")

# ---- the module ports
for n in sorted(ignored):
    for scalar in list(port_bits):
        if re.sub(r"\[\d+\]$", "", scalar) == n and port_bits[scalar][0] == "output":
            del port_bits[scalar]
for scalar, (d, b) in port_bits.items():
    if d == "input":
        cut_in[scalar] = b
    elif not is_x(b):
        cut_out[scalar] = b
    elif scalar in cut_out:
        del cut_out[scalar]

gate_ports_out = {}
for raw, source in sinks.items():
    if raw in raw_port and raw_port[raw] in cut_out:
        gate_ports_out[raw_port[raw]] = clean(final(source))
for scalar in port_bits:	# from the pad's own record: also what ecp_vlog drops as passed-through, and a gearbox's output at the pad
    r = pad_rec.get(scalar) or pad_rec.get(scalar + "[0]")
    if r and r.get("data") and scalar in cut_out:
        gate_ports_out[scalar] = clean(final(r["data"]))
for scalar, b in port_bits.items():
    if b[0] == "output" and scalar in cut_out and scalar not in gate_ports_out:
		# a constant or undriven output has no route to the pad in the decompiled netlist
        err(f"output {scalar}: not driven in the bitstream")
for name in sorted(set(gate_out) - set(cut_out)):
    if name.startswith(("bb.", "ctl.", "pad.")):
        if not any(name == k for k in cut_out):
            del gate_out[name]	# undefined on the Yosys side (x), or settled statically above
for name in cut_out:
    if name not in gate_out and name not in gate_ports_out:
        err(f"{name}: no driver on the bitstream side")
        gate_out[name] = None

# gold.json
gports = {}
for name, b in cut_in.items():
    gports[name] = {"direction": "input", "bits": [b]}
for name in gate_in - set(cut_in):	# only the bitstream uses it: an input of nothing on the Yosys side
    b = new_bit()
    gports[name] = {"direction": "input", "bits": [b]}
for name, b in cut_out.items():
    gports[name] = {"direction": "output", "bits": [b]}
gold["ports"] = gports
gold["cells"] = gold_cells
nn = {}
for n, ni in gold["netnames"].items():	# hidden names keep their (long) life out of the way
    nn[n] = ni
for root, n in alias.items():
    nn["n." + n] = {"hide_name": 0, "bits": [name2bit[n]], "attributes": {}}
for name, spec in gports.items():
    nn[name] = {"hide_name": 0, "bits": spec["bits"], "attributes": {}}
gold["netnames"] = nn
j_gold["modules"] = {top: gold}
os.makedirs(out, exist_ok=True)
json.dump(j_gold, open(os.path.join(out, "gold.json"), "w"))

# gate.v
in_names = set(n for n, s in gports.items() if s["direction"] == "input")
out_names = set(n for n, s in gports.items() if s["direction"] == "output")
v = [slice_def, f"module {top}("]
v.append(",\n".join("\t" + clean(n) for n in sorted(in_names | out_names)))
v.append(");")
v += [f"input {clean(n)};" for n in sorted(in_names)]
v += [f"output {clean(n)};" for n in sorted(out_names)]
declared = set(in_names | out_names)
wires = set()
for inst, params, p, mode in gate_slice_text:
    wires |= {final(t) for t in p.values()}
for typ, inst, params, pins in insts:
    wires |= {final(t) for t in pins.values()}
wires |= {final(s) for s in sinks.values()}
for w in sorted(wires - declared):
    v.append(f"wire {clean(w)};")
v += gate_assign
for name in sorted(out_names):
    expr = gate_ports_out.get(name) if name in gate_ports_out else gate_out.get(name)
    if expr is not None:
		# no driver: stays undriven, the proof fails unless the Yosys side leaves it undefined
        v.append(f"assign {clean(name)} = {expr};")
for inst, params, p, mode in gate_slice_text:
    if mode == "DPRAM":
        params = dict(params, MODE='"LOGIC"')	# the RAM itself is cut out above
    p = dict(p)
    if "LSR" not in p:
        conn_lsr = ".LSR(1'b0)"
    else:
        conn_lsr = f".LSR({clean(final(p.pop('LSR')))})"
    conns = [conn_lsr] + [f".{k}({clean(final(t))})" for k, t in p.items()]
    plist = ", ".join(f".{k}({x})" for k, x in params.items())
    v.append(f"ECP5_SLICE #({plist}) \\{inst}  ({', '.join(conns)});")
v.append("endmodule")
open(os.path.join(out, "gate.v"), "w").write("\n".join(v) + "\n")

res = "gate nets %d, named %d, ambiguous %d; %d flip-flops, %d RAM bits, %d EBR, %d MULT18, %d ALU54, %d pads (%d cut), %d other blocks" % (
    len(names), len(alias), ambiguous, stats["ff"], stats["ram"], stats["ebr"], stats["mult"], stats["alu"], stats["pads"], len(pads_cut), stats["blocks"])
print(("STATIC ok " + res) if not errors else ("STATIC FAIL " + "; ".join(errors[:8]) + f" ({len(errors)} errors; {res})"))

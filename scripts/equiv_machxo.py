#!/usr/bin/env python3
# equiv_machxo.py <synth.json> <raw.v> <hard.v> <names.json> <routed.json> <top> <out dir> [ignored outputs]   (MachXO2 / XO3 / XO3D formal check,
# scripts/equiv_machxo.sh; the counterpart of scripts/equiv_ecp5.py) prepares the Yosys netlist and the decompiled bitstream for Yosys' equiv passes: writes
# <out dir>/gold.json and gate.v with equal port lists, and compares here what the passes cannot see.
#  - Nets: every net of the bitstream (raw.v from tools/machxo_vlog.py) is named after the net of nextpnr's routed netlist (--write) that covers the same
#    routing wires, and that name is added to the Yosys netlist's bit. Both sides get "n.<net>", so equiv_make pairs them. Names only steer the proof: a
#    wrong name makes it fail.
#  - Hard cells (DP8KC, TRELLIS_DPR16X4, oscillator, PLL and its reference select, clock mux, global reset, edge clock cells) are cut out on both sides: outputs become module inputs "bb.<cell>.<pin>", the signal each input pin sees (inversion
#    muxes applied, an open pin read as the part reads it) a module output of that name, proven equal. Settings and contents are compared here.
#  - Flip-flops: the clock each one sees (after its CLKMUX) becomes a module output "ctl.<Q net>.CLK", since the proof has no notion of clocks, and REGSET,
#    SRMODE, GSR are compared here. The rest (D, CE, LSR) is proven.
#  - Pads: a pad's data and enable (high = z) are module outputs "pad.<port>.I", ".T", taken from the IO register when the pad's mux says so; what it reads is a module input.
#  - IO registers (IOLOGIC; IFS1P3xx, OFS1P3xx, IDDRXE, ODDRXE, gearing x2 / x4 / 7:1) and latches are cut out too: Q a module input, what each input pin sees (after the muxes) a module
#    output. The latch's output is the same function by the shared model only, its reset value is not compared.
#  - Every flip-flop, hard cell and distributed RAM bit must have its partner on the other side. A cell of any other type on either side is refused.
# Pins Yosys leaves undefined (x) are not compared. Prints a summary and any errors; "STATIC ok ..." or "STATIC FAIL ...".
import json, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import machxo_efb

synth, raw_v, hard_v, names_json, routed, top, out = sys.argv[1:8]
ignored = set(sys.argv[8:])
errors = []
err = lambda msg: errors.append(msg)
# gearing: Yosys cell -> the IOLOGIC's MODE (and LVDS71), number of bits, the IOLOGIC's data pins
GEAR_IN = {"IDDRX2E": ("IDDR2", 4, "RXD"), "IDDRX4B": ("IDDR4/NO", 8, "RXDA"), "IDDRX71A": ("IDDR4/YES", 7, "RXDA")}
GEAR_OUT = {"ODDRX2E": ("ODDR2", 4), "ODDRX4B": ("ODDR4/NO", 8), "ODDRX71A": ("ODDR4/YES", 7)}
COMB = ("LUT4", "PFUMX", "L6MUX21", "CCU2D", "TRELLIS_FF", "VHI", "VLO", "TRELLIS_IO", "$_TBUF_", "XO2_LATCH", "IDDRXE", "ODDRXE") + tuple(GEAR_IN) + tuple(GEAR_OUT)
PLL_IN = ["CLKI", "CLKFB", "PHASESEL1", "PHASESEL0", "PHASEDIR", "PHASESTEP", "LOADREG", "STDBY", "PLLWAKESYNC", "RST", "RESETM", "RESETC", "RESETD", "ENCLKOP", "ENCLKOS", "ENCLKOS2", "ENCLKOS3"]
PLL_OUT = ["CLKOP", "CLKOS", "CLKOS2", "CLKOS3", "LOCK", "INTLOCK", "DPHSRC", "CLKINTFB"]
PLL_PAR = [o + "_DIV" for o in ("CLKI", "CLKFB", "CLKOP", "CLKOS", "CLKOS2", "CLKOS3")] + [o + s for o in ("CLKOP", "CLKOS", "CLKOS2", "CLKOS3") for s in ("_CPHASE", "_FPHASE", "_ENABLE")] + ["FEEDBK_PATH"]
# Yosys cell: bitstream's module, input pins, output pins, settings compared when the netlist sets them
CUT = {"OSCH": ("OSCH", ["STDBY"], ["OSC"], ["NOM_FREQ"]), "OSCJ": ("OSCJ", ["STDBY"], ["OSC"], ["NOM_FREQ"]), "EHXPLLJ": ("EHXPLLJ", PLL_IN, PLL_OUT, PLL_PAR),
	"DCMA": ("DCMA", ["CLK0", "CLK1", "SEL"], ["DCMOUT"], []), "GSR": ("MACHXO_GSR", ["GSR"], [], ["GSRMODE"]),
	"ECLKSYNCA": ("ECLKSYNCA", ["ECLKI", "STOP"], ["ECLKO"], []), "CLKDIVC": ("CLKDIVC", ["CLKI", "RST", "ALIGNWD"], ["CDIV1", "CDIVX"], ["DIV"]),
	"ECLKBRIDGECS": ("ECLKBRIDGECS", ["CLK0", "CLK1", "SEL"], ["ECSOUT"], []), "PLLREFCS": ("PLLREFCS", ["CLK0", "CLK1", "SEL"], ["PLLCSOUT"], []),
	"DQSDLLC": ("DQSDLLC", ["CLK", "RST", "UDDCNTLN", "FREEZE"], ["LOCK", "DQSDEL"], ["DEL_ADJ", "DEL_VAL", "LOCK_SENSITIVITY", "FORCE_MAX_DELAY", "GSR"]),
	"DLLDELC": ("DLLDELC", ["CLKI", "DQSDEL"], ["CLKO"], []),	# DLLDELC: the vendor flow writes one setting whatever its parameters
	# EFB: its settings are the register image (tools/machxo_efb.py), compared below; the PLL port and UFMSN are not modelled
	"EFB": ("EFB", [p for p in machxo_efb.EFB_IN if not p.startswith("PLL") and p != "UFMSN"],
		[p for p in machxo_efb.EFB_OUT if not p.startswith("PLL")], []),
	"EFBB": ("EFBB", [p for p in machxo_efb.EFB_IN + machxo_efb.EFB_TAMPER_IN if not p.startswith("PLL") and p != "UFMSN"],
		[p for p in machxo_efb.EFB_OUT + machxo_efb.EFB_TAMPER_OUT if not p.startswith("PLL")], [])}


def mod_of(path, name=None):
	j = json.load(open(path))
	mods = {n: m for n, m in j["modules"].items() if "blackbox" not in m.get("attributes", {})}
	return j, mods, (mods[name] if name else next(iter(mods.values())))


j_gold, mods, gold = mod_of(synth, top)
# An ECLKSYNCA whose STOP is constant low is a plain path on the part (nextpnr leaves it unset, as the vendor flow does): its output bit becomes its
# input bit everywhere
for cname, c in list(gold["cells"].items()):
	if c["type"] == "ECLKSYNCA" and c["connections"].get("STOP", ["0"])[0] in ("0", "x", "z"):
		o, i = c["connections"]["ECLKO"][0], c["connections"]["ECLKI"][0]
		del gold["cells"][cname]
		for x in list(gold["cells"].values()):
			x["connections"] = {p: [i if b == o else b for b in bits] for p, bits in x["connections"].items()}
		for x in list(gold["netnames"].values()) + list(gold["ports"].values()):
			x["bits"] = [i if b == o else b for b in x["bits"]]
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
names = {k.lstrip("\\"): v for k, v in names.items()}
if multi:
	err(f"{len(multi)} nets with several drivers in the decompiled netlist, first: {multi[0][:3]}")
text = open(raw_v).read()
body = text[text.index("module gate_raw("):]
head, body = body.split(");", 1)
ports_raw = dict((m.group(2).lstrip("\\"), m.group(1)) for m in re.finditer(r"^\s*(input|output|inout) wire (\S+)\s*,?\s*$", head, re.M))
sinks = {m.group(1).lstrip("\\"): m.group(2).lstrip("\\") for m in re.finditer(r"^assign (\S+)\s+=\s+(\S+)\s*;", body, re.M)}
insts = []
inst_re = re.compile(r"^(MACHXO_\w+|OSC[HJ]|EHXPLLJ|DCMA|ECLKSYNCA|CLKDIVC|ECLKBRIDGECS|PLLREFCS|DQSDLLC|DLLDELC|EFBB?)\s*(?:#\((.*?)\)\s*)?(\S+)\s*\((.*?)\);", re.M | re.S)
for m in inst_re.finditer(body):
	params = {p.group(1): p.group(2) for p in re.finditer(r"\.(\w+)\(([^()]*)\)", m.group(2) or "")}
	pins = {p.group(1): p.group(2).strip().lstrip("\\") for p in re.finditer(r"\.(\w+)\(\s*(.*?)\s*\)\s*(?:,|$)", m.group(4), re.M)}
	insts.append((m.group(1), m.group(3), params, pins))
hard = {}
for m in re.finditer(r'^defparam (\S+?)\.(\w+) = "(.*)";$', open(hard_v).read(), re.M):
	hard.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
for typ, inst, params, pins in insts:
	if typ not in ("MACHXO_SLICE", "MACHXO_EBR", "MACHXO_DCC", "MACHXO_IOLOGIC") and typ not in [v[0] for v in CUT.values()]:
		err(f"{typ} {inst}: not covered by the formal check")
	if typ == "MACHXO_DCC" and "CE" in pins:
		err(f"{inst}: clock buffer with a routed CE: not covered by the formal check")
for cname, c in gold["cells"].items():
	if c["type"] not in COMB + ("DP8KC", "FIFO8KB", "TRELLIS_DPR16X4", "$scopeinfo") and c["type"] not in CUT:
		err(f"cell {cname} of type {c['type']}: not covered by the formal check")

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
next_bit = max([b for ni in gold["netnames"].values() for b in ni["bits"] if isinstance(b, int)] + [1]) + 1
gold_cells = {n: c for n, c in gold["cells"].items() if c["type"] != "$scopeinfo"}
cut_out, cut_in = {}, {}	# gold: output port -> bit, input port -> bit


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
stats = dict(ff=0, ram=0, ebr=0)


def sv(params, n, d):
	return params.get(n, f'"{d}"').strip('"')


def pin_expr(pins, name, inv=False):
	"""a pin of the bitstream, an unrouted one reads 0 on these parts"""
	if name not in pins:
		return "1'b1" if inv else "1'b0"
	w = clean(final(pins[name]))
	return "~" + w if inv else w


# ---- pads: a tristate buffer or an IO buffer cell at a port goes; the pad's data and enable are compared, what it reads is an input
padmux = {m.group(1): (m.group(2), m.group(3)) for m in re.finditer(r"^// padmux (\S+) (\S+) (\S+)$", text, re.M)}
bit2port = {b: s for s, (d, b) in port_bits.items()}
pad_drive = {}	# scalar port -> (data bit, enable bit, high = z)
for cname, c in list(gold_cells.items()):
	con = c["connections"]
	if c["type"] == "$_TBUF_":
		pad = con["Y"][0]
	elif c["type"] == "TRELLIS_IO":
		pad = con["B"][0]
	else:
		continue
	s = bit2port.get(pad)
	if s is None or s in pad_drive:
		err(f"{c['type']} {cname}: not alone on a port")
		continue
	del gold_cells[cname]
	if c["type"] == "$_TBUF_":
		pad_drive[s] = (con["A"][0], gold_not(con["E"][0]))
		port_bits[s] = ("input", pad)
	else:
		if "I" in con or "T" in con:
			pad_drive[s] = (con.get("I", ["x"])[0], con.get("T", ["0"])[0])
		port_bits[s] = ("input", con.get("O", [pad])[0])
	for cand in (s, s + "[0]"):
		raw_port[cand + "$O"] = s
		raw_port.pop(cand + "$I", None)


def pad_src(s):
	"""the bitstream's nets for a pad's data and enable, the pad's muxes applied"""
	for cand in (s, s + "[0]"):
		dm, tm = padmux.get(cand, ("PADDO", "PADDT"))
		d, t = cand + "$IOLDO" if dm == "IOLDO" else sinks.get(cand + "$I"), cand + "$IOLTO" if tm == "IOLTO" else sinks.get(cand + "$T")
		if d or t:
			return d, t
	return None, None


for s, (i, t) in pad_drive.items():
	d_tok, t_tok = pad_src(s)
	gold_out(f"pad.{s}.I", i)
	gold_out(f"pad.{s}.T", t)
	if d_tok:
		gate_out[f"pad.{s}.I"] = clean(final(d_tok))
	gate_out[f"pad.{s}.T"] = clean(final(t_tok)) if t_tok else "1'b0"	# no enable pin: it always drives


# ---- IO registers: Q and D by the pad, clock, enable and reset after the IOLOGIC's muxes (tools/machxo_slice_sim.v)
stats["iol"] = 0
io_ffs = {cname: c for cname, c in gold_cells.items() if c["type"] == "TRELLIS_FF" and "ioff_dir" in c.get("attributes", {})}
iol_ins = {}	# data bit -> Yosys cell of an input register
iol_q = {}	# output bit -> Yosys cell of an output or tristate register
for cname, c in gold_cells.items():
	if c["type"] == "IDDRXE" or c["type"] in GEAR_IN:
		iol_ins[c["connections"]["D"][0]] = cname
	elif c["type"] == "ODDRXE" or c["type"] in GEAR_OUT:
		iol_q[c["connections"]["Q"][0]] = cname
for cname, c in io_ffs.items():
	if c["attributes"]["ioff_dir"].strip() == "input":
		iol_ins[c["connections"]["DI"][0]] = cname
	else:
		iol_q[c["connections"]["Q"][0]] = cname
iol_used = set()


def iol_ctl(bb, params, pins, clk_sel, ce_sel, lsr_sel, gclk, gce, glsr):
	gate_out[bb + "CLK"] = pin_expr(pins, "CLK") if sv(params, clk_sel, "0") == "CLK" else "1'b0"
	gold_out(bb + "CLK", gclk)
	lsr = pin_expr(pins, "LSR", sv(params, "LSRMUX", "LSR") == "INV")
	gate_out[bb + "LSR"] = lsr if sv(params, lsr_sel, "0") == "LSRMUX" else "1'b0"
	gold_out(bb + "LSR", glsr)
	if gce is not None:
		inv = sv(params, "CEMUX", "CE") == "INV"
		ce = pin_expr(pins, "CE", inv) if "CE" in pins else ("1'b0" if inv else "1'b1")
		gate_out[bb + "CE"] = ce if sv(params, ce_sel, "1") == "CEMUX" else "1'b1"
		gold_out(bb + "CE", gce)


def iol_ff(inst, params, pins, what, cname, gate_d, clk_sel, ce_sel, lsr_sel, regset, regmode, q_pin):
	"""an IO register, from a TRELLIS_FF marked for the IOLOGIC"""
	c = gold_cells[cname]
	con, par = c["connections"], c["parameters"]
	bb = f"bb.{inst}.{what}."
	iol_used.add(cname)
	stats["iol"] += 1
	if sv(params, "MODE", "NONE") != "IREG_OREG":
		err(f"{inst}: MODE {sv(params, 'MODE', 'NONE')} for the register {cname}")
	if sv(params, regmode, "FF") != "FF":
		err(f"{inst}: {regmode} {sv(params, regmode, 'FF')} for the register {cname}")
	lsr_used = con.get("LSR", ["0"])[0] != "0" or plain(par.get("LSRMUX"), "LSR") != "LSR"
	checks = [("REGSET", plain(par.get("REGSET"), "RESET"), sv(params, regset, "RESET")), ("GSR", plain(par.get("GSR"), "ENABLED"), sv(params, "GSR", "ENABLED"))]
	if lsr_used:
		checks.append(("SRMODE", plain(par.get("SRMODE"), "LSR_OVER_CE"), sv(params, "SRMODE", "ASYNC")))
	for name, a, b in checks:
		if a != b:
			err(f"IO register {cname}: {name} {a} in the netlist, {b} in the bitstream")
	gate_out[bb + "D"] = gate_d
	gold_out(bb + "D", con["DI"][0])
	mux = lambda pin, dflt: plain(par.get(pin + "MUX"), pin)
	ge = con.get("CE", ["1"])[0]
	gce = {"1": "1", "0": "0", "INV": gold_not(ge)}.get(mux("CE", "CE"), ge)
	gclk = gold_not(con["CLK"][0]) if mux("CLK", "CLK") == "INV" else con["CLK"][0]
	gl = con.get("LSR", ["0"])[0]
	glsr = gold_not(gl) if mux("LSR", "LSR") == "INV" else gl
	iol_ctl(bb, params, pins, clk_sel, ce_sel, lsr_sel, gclk, gce, glsr)
	cut_in[bb + "Q"] = con["Q"][0]
	gate_in.add(bb + "Q")
	gate_assign.append(f"assign {clean(final(pins[q_pin]))} = {clean(bb + 'Q')};")


for typ, inst, params, pins in insts:
	if typ != "MACHXO_IOLOGIC":
		continue
	if "INDD" in pins:
		gate_assign.append(f"assign {clean(final(pins['INDD']))} = {pin_expr(pins, 'PADDI')};")
	mode = sv(params, "MODE", "NONE")
	mode_g = mode + ("/" + sv(params, mode + "_LVDS71", "NONE") if mode in ("IDDR4", "ODDR4") else "")
	if "IP" in pins or "IN" in pins or any(p.startswith("RXD") for p in pins):
		pad = final(pins.get("PADDI", "?"))
		cname = iol_ins.get(port_bits.get(pad, (0, None))[1])
		if cname is None:
			err(f"{inst}: an input register at {pad}, not in the netlist")
		elif gold_cells[cname]["type"] == "IDDRXE":
			c = gold_cells[cname]
			con = c["connections"]
			iol_used.add(cname)
			stats["iol"] += 1
			if mode != "IDDR_ODDR":
				err(f"{inst}: MODE {mode} for the DDR register {cname}")
			if plain(c["parameters"].get("GSR"), "ENABLED") != sv(params, "GSR", "ENABLED"):
				err(f"DDR register {cname}: GSR differs")
			bb = f"bb.{inst}.in."
			iol_ctl(bb, params, pins, "CLKIMUX", "CEIMUX", "LSRIMUX", con["SCLK"][0], None, con.get("RST", ["0"])[0])
			for gp, gt in (("Q0", "IP"), ("Q1", "IN")):
				if gp in con:
					cut_in[bb + gp] = con[gp][0]
				if gt in pins:
					gate_in.add(bb + gp)
					gate_assign.append(f"assign {clean(final(pins[gt]))} = {clean(bb + gp)};")
		elif gold_cells[cname]["type"] in GEAR_IN:
			c = gold_cells[cname]
			con = c["connections"]
			want, n, q = GEAR_IN[c["type"]]
			iol_used.add(cname)
			stats["iol"] += 1
			if mode_g != want:
				err(f"{inst}: MODE {mode_g} for the gearing {cname} ({want})")
			if plain(c["parameters"].get("GSR"), "ENABLED") != sv(params, "GSR", "ENABLED"):
				err(f"gearing {cname}: GSR differs")
			bb = f"bb.{inst}.in."	# reset through the output side's mux (as the vendor flow sets it, tools/machxo_slice_sim.v)
			iol_ctl(bb, params, pins, "CLKIMUX", "CEIMUX", "LSROMUX", con["SCLK"][0], None, con.get("RST", ["0"])[0])
			for gp, gt in (("ECLK", "ECLK"), ("ALIGNWD", "SLIP")):
				gold_out(bb + gp, con.get(gp, ["0"])[0])
				gate_out[bb + gp] = pin_expr(pins, gt)
			for i in range(n):
				gp, gt = f"Q{i}", f"{q}{i}"
				if gp in con:
					cut_in[bb + gp] = con[gp][0]
				if gt in pins:
					gate_in.add(bb + gp)
					gate_assign.append(f"assign {clean(final(pins[gt]))} = {clean(bb + gp)};")
		else:
			if "IN" in pins or any(p.startswith("RXD") for p in pins):
				err(f"{inst}: IN or gearing outputs read, with an IO register of one edge")
			iol_ff(inst, params, pins, "in", cname, pin_expr(pins, "PADDI"), "CLKIMUX", "CEIMUX", "LSRIMUX", "FF_REGSET", "FF_INREGMODE", "IP")
	if "IOLDO" in pins:
		s = raw_port.get(pins["IOLDO"].replace("$IOLDO", "$O"), pins["IOLDO"].replace("$IOLDO", ""))
		s = re.sub(r"\[0\]$", "", s) if s not in port_bits else s
		b = pad_drive[s][0] if s in pad_drive else port_bits.get(s, (0, None))[1]
		cname = iol_q.get(b)
		if cname is None:
			err(f"{inst}: an output register at {s}, not in the netlist")
		elif gold_cells[cname]["type"] == "ODDRXE":
			c = gold_cells[cname]
			con = c["connections"]
			iol_used.add(cname)
			stats["iol"] += 1
			if mode != "IDDR_ODDR":
				err(f"{inst}: MODE {mode} for the DDR register {cname}")
			if plain(c["parameters"].get("GSR"), "ENABLED") != sv(params, "GSR", "ENABLED"):
				err(f"DDR register {cname}: GSR differs")
			bb = f"bb.{inst}.out."
			iol_ctl(bb, params, pins, "CLKOMUX", "CEOMUX", "LSROMUX", con["SCLK"][0], None, con.get("RST", ["0"])[0])
			for gp, gt in (("D0", "OPOS"), ("D1", "ONEG")):
				gold_out(bb + gp, con[gp][0])
				gate_out[bb + gp] = pin_expr(pins, gt)
			cut_in[bb + "Q"] = b
			gate_in.add(bb + "Q")
			gate_assign.append(f"assign {clean(final(pins['IOLDO']))} = {clean(bb + 'Q')};")
		elif gold_cells[cname]["type"] in GEAR_OUT:
			c = gold_cells[cname]
			con = c["connections"]
			want, n = GEAR_OUT[c["type"]]
			iol_used.add(cname)
			stats["iol"] += 1
			if mode_g != want:
				err(f"{inst}: MODE {mode_g} for the gearing {cname} ({want})")
			if plain(c["parameters"].get("GSR"), "DISABLED") != sv(params, "GSR", "ENABLED"):	# nextpnr's default for output gearing, as the vendor flow's
				err(f"gearing {cname}: GSR differs")
			bb = f"bb.{inst}.out."
			iol_ctl(bb, params, pins, "CLKOMUX", "CEOMUX", "LSROMUX", con["SCLK"][0], None, con.get("RST", ["0"])[0])
			for gp, gt in [("ECLK", "ECLK")] + [(f"D{i}", f"TDX{i}") for i in range(n)]:
				gold_out(bb + gp, con.get(gp, ["0"])[0])
				gate_out[bb + gp] = pin_expr(pins, gt)
			cut_in[bb + "Q"] = b
			gate_in.add(bb + "Q")
			gate_assign.append(f"assign {clean(final(pins['IOLDO']))} = {clean(bb + 'Q')};")
		else:
			iol_ff(inst, params, pins, "out", cname, pin_expr(pins, "OPOS"), "CLKOMUX", "CEOMUX", "LSROMUX", "OUTREG_REGSET", "OUTREG_OUTREGMODE", "IOLDO")
	if "IOLTO" in pins:
		s = raw_port.get(pins["IOLTO"].replace("$IOLTO", "$O"), pins["IOLTO"].replace("$IOLTO", ""))
		s = re.sub(r"\[0\]$", "", s) if s not in port_bits else s
		cname = iol_q.get(pad_drive[s][1] if s in pad_drive else None)
		if cname is None or gold_cells[cname]["type"] != "TRELLIS_FF":
			err(f"{inst}: a tristate register at {s}, not in the netlist")
		else:
			iol_ff(inst, params, pins, "tri", cname, pin_expr(pins, "TS", sv(params, "TSMUX", "TS") == "INV"), "CLKOMUX", "CEOMUX", "LSROMUX", "TSREG_REGSET", "TSREG_OUTREGMODE", "IOLTO")
for cname in iol_used:
	del gold_cells[cname]
for cname, c in gold_cells.items():
	if c["type"] in ("IDDRXE", "ODDRXE") + tuple(GEAR_IN) + tuple(GEAR_OUT):
		err(f"{c['type']} {cname}: not found in the bitstream")

# ---- latches: Q a module input; the signal that opens the latch, data and reset compared
stats["latch"] = 0
gold_latch = {c["connections"]["Q"][0]: (cname, c) for cname, c in gold_cells.items() if c["type"] == "XO2_LATCH"}
latch_seen = set()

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
bit2name = {name2bit[n]: n for n in alias.values()}

# ---- the bitstream's slices
slices = [(inst, params, pins) for typ, inst, params, pins in insts if typ == "MACHXO_SLICE"]
readers = {}
for _, inst, _, pins in insts:
	for n, v in pins.items():
		if n not in ("OFX0", "OFX1"):
			readers.setdefault(v, []).append((inst, n))
slice_pins = {inst: pins for inst, _, pins in slices}


def ofx_read(tok, seen):
	"""is the output of a wide mux read: by a pin other than the next mux's input, by a port, or by a next mux whose own output is read"""
	if tok in seen:
		return False
	seen.add(tok)
	if tok in sinks.values():
		return True
	for inst, n in readers.get(tok, ()):
		if n not in ("FXA", "FXB") or ("OFX1" in slice_pins.get(inst, {}) and ofx_read(slice_pins[inst]["OFX1"], seen)):
			return True
	return False


rams_seen = set()
gate_slices = []
for inst, params, pins in slices:
	p = dict(pins)
	mode = sv(params, "MODE", "LOGIC")
	if mode not in ("LOGIC", "NONE", "CCU2", "DPRAM", "RAMW"):
		err(f"{inst}: MODE {mode} not covered")
	if sv(params, "REGMODE", "FF") == "LATCH":
		for k in "01":
			q = p.pop("Q" + k, None)
			if q is None:
				continue
			net = alias.get(q)
			gb = name2bit.get(net) if net else None
			if gb not in gold_latch:
				err(f"{inst}: latch Q{k} (net {net or q}) has no latch in the netlist")
				continue
			latch_seen.add(gb)
			stats["latch"] += 1
			cname, c = gold_latch[gb]
			bb = f"bb.latch.{net}."
			cut_in[bb + "Q"] = gb
			gate_in.add(bb + "Q")
			gate_assign.append(f"assign {clean(final(q))} = {clean(bb + 'Q')};")
			gate_out[bb + "D"] = pin_expr(pins, f"DI{k}" if sv(params, f"REG{k}_SD", "1") == "1" else f"M{k}")
			gold_out(bb + "D", c["connections"]["D"][0])
			# the slice's latch is open while its clock, after CLKMUX, is low and its enable high
			clk = pin_expr(pins, "CLK", sv(params, "CLKMUX", "CLK") in ("INV", "1"))
			cem = sv(params, "CEMUX", "CE") in ("INV", "0")
			ce = pin_expr(pins, "CE", cem) if "CE" in pins else ("1'b0" if cem else "1'b1")
			gate_out[bb + "OPEN"] = f"~({clk}) & {ce}"
			e = c["connections"]["E"][0]
			gold_out(bb + "OPEN", gold_not(e) if plain(c["parameters"].get("ENMUX"), "EN") == "INV" else e)
			gate_out[bb + "LSR"] = "1'b0" if sv(params, "LSRONMUX", "LSRMUX") == "0" else pin_expr(pins, "LSR", sv(params, "LSRMUX", "LSR") == "INV")
			gold_out(bb + "LSR", "0")
	elif sv(params, "REGMODE", "FF") != "FF":
		err(f"{inst}: REGMODE {sv(params, 'REGMODE', 'FF')} not covered by the formal check")
	if mode == "DPRAM":
		wck_inv = sv(params, "WCKMUX", "CLK") in ("INV", "1")
		wre_inv = sv(params, "WREMUX", "INV") in ("INV", "1")
		for k in "01":
			f = pins.get("F" + k)
			if f is None:
				continue
			p.pop("F" + k)
			if "OFX" + k in pins:	# every slice's wide mux output has a fixed link to the FX inputs of its neighbours: only a read one counts
				if ofx_read(pins["OFX" + k], set()):
					err(f"{inst}: OFX{k} used in a DPRAM slice, not handled")
				p.pop("OFX" + k)
			name = final(f)
			net = alias.get(f)
			gb = name2bit.get(net) if net else None
			if gb not in gold_ram:
				# an output nothing reads: a 16x4 cell with bits to spare (DI, FXA, FXB are fixed wires every slice has)
				if "Q" + k not in pins and f not in sinks.values() and sum(v == f for _, _, _, q in insts for n, v in q.items() if n not in ("FXA", "FXB", "DI0", "DI1")) <= 1:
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
			for i, pin in enumerate("ABCD"):	# the LUT address is {D, C, B, A} on these parts, tools/machxo_slice_sim.v
				gate_out[f"{bb}.RAD{i}"] = pin_expr(pins, pin + k)
				gold_out(f"{bb}.RAD{i}", r["rad"][i])
			for i in range(4):
				gate_out[f"{bb}.WAD{i}"] = pin_expr(pins, f"WAD{i}")
				gold_out(f"{bb}.WAD{i}", r["wad"][i])
			gate_out[bb + ".WD"] = pin_expr(pins, "WD" + k)
			gold_out(bb + ".WD", r["wd"])
			gate_out[bb + ".WRE"] = pin_expr(pins, "WRE", wre_inv)
			gold_out(bb + ".WRE", r["wre"])
			gate_out[bb + ".WCK"] = pin_expr(pins, "WCK", wck_inv)
			gold_out(bb + ".WCK", r["wck"])
			v = params.get(f"LUT{k}_INITVAL")
			got = int(v.split("'b")[1], 2) if v else 0xffff
			for a in range(16):
				if r["init"][a] in "01" and int(r["init"][a]) != (got >> a) & 1:
					err(f"{r['cell']} bit {r['bit']}: distributed RAM contents differ at address {a}")
					break
	gate_slices.append((inst, params, p, mode))
for gb, r in gold_ram.items():
	if gb not in rams_seen and gb in bit2name:
		err(f"{r['cell']} bit {r['bit']}: not found in the bitstream")

for gb, (cname, c) in gold_latch.items():
	if gb not in latch_seen:
		err(f"latch {cname}: not found in the bitstream")
	del gold_cells[cname]

# ---- flip-flops
gold_ff = {c["connections"]["Q"][0]: (cname, c) for cname, c in gold_cells.items() if c["type"] == "TRELLIS_FF"}
ff_seen = set()
for inst, params, p, mode in gate_slices:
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
		checks = [("REGSET", plain(par.get("REGSET"), "RESET"), sv(params, f"REG{k}_REGSET", "SET")),
			("GSR", plain(par.get("GSR"), "ENABLED"), sv(params, "GSR", "ENABLED"))]
		if lsr_used:
			checks.append(("SRMODE", plain(par.get("SRMODE"), "LSR_OVER_CE"), sv(params, "SRMODE", "LSR_OVER_CE")))
		for what, a, b in checks:
			if a != b:
				err(f"flip-flop {cname}: {what} {a} in the netlist, {b} in the bitstream")
		port = f"ctl.{net}.CLK"
		gate_out[port] = pin_expr(p, "CLK", sv(params, "CLKMUX", "CLK") in ("INV", "1"))
		b = c["connections"]["CLK"][0]
		gold_out(port, gold_not(b) if plain(par.get("CLKMUX"), "CLK") == "INV" else b)
for gb, (cname, c) in gold_ff.items():
	if gb not in ff_seen and gb in bit2name:
		err(f"flip-flop {cname}: not found in the bitstream")
	elif gb not in ff_seen:	# nextpnr has no routed net for it: its output must be unused
		q = next((n for n, x in name2bit.items() if x == gb), "?")
		err(f"flip-flop {cname}: its output net {q} has no routing")

# ---- block RAM
EBR_OUT = [f"DO{s}{i}" for s in "AB" for i in range(9)]
hard_pair = {inst: pins for typ, inst, _, pins in insts if typ == "MACHXO_EBR"}
pairs_seen = set()


def ebr_mux(v, mux):
	return "1'b1" if mux == "1" else "1'b0" if mux == "0" else {"1'b1": "1'b0", "1'b0": "1'b1"}.get(v, "~" + v) if mux == "INV" else v


for cname, c in list(gold_cells.items()):
	if c["type"] != "DP8KC":
		continue
	del gold_cells[cname]
	m = re.fullmatch(r"X(\d+)/Y(\d+)/(\w+)", bel_of.get(cname, ""))
	if not m:
		err(f"DP8KC {cname}: no location in the routed netlist")
		continue
	inst = f"R{m.group(2)}C{m.group(1)}_{m.group(3)}"
	h, pins = hard.get(inst), hard_pair.get(inst, {})
	if h is None:
		err(f"DP8KC {cname}: nothing at {inst} in the bitstream")
		continue
	pairs_seen.add(inst)
	stats["ebr"] += 1
	bb = f"bb.{cname}."
	par, con = c["parameters"], c["connections"]
	pdp = num(par.get("DATA_WIDTH_A", "9")) == "18"	# Yosys' x18 write port: nextpnr writes it as PDPW8KC, the read width on B
	cmp_ = [("MODE", "PDPW8KC" if pdp else "DP8KC", h["MODE"])]
	if pdp:
		cmp_.append(("DATA_WIDTH_B", num(par.get("DATA_WIDTH_B", "18")), h["DATA_WIDTH_R"].strip()))
	else:
		cmp_ += [(n, num(par.get(n, "9")), h[n].strip()) for n in ("DATA_WIDTH_A", "DATA_WIDTH_B")]
		cmp_ += [(n, plain(par.get(n), "NORMAL"), h[n]) for n in ("WRITEMODE_A", "WRITEMODE_B")]
	cmp_ += [(n, plain(par.get(n), "NOREG"), h[n]) for n in ("REGMODE_A", "REGMODE_B")]
	cmp_.append(("RESETMODE", plain(par.get("RESETMODE"), "SYNC"), h["RESETMODE"]))
	for n, a, b in cmp_:
		if a != b:
			err(f"DP8KC {cname}: {n} {a} in the netlist, {b} in the bitstream")
	# contents: 16 18-bit words with 2 bits of padding per INITVAL, as nextpnr's bitstream.cc
	mem = [int(x, 16) for x in open(h["INITFILE"]).read().split()]
	bad = None
	for i in range(0x20):
		v = plain(par.get("INITVAL_%02X" % i), "0" * 320)
		if v.startswith("0x"):
			v = bin(int(v, 16))[2:]
		v = v.zfill(320)[::-1]
		for q in range(16):
			for k in range(18):
				if v[20 * q + k] in "01" and int(v[20 * q + k]) != (mem[i * 32 + q * 2 + k // 9] >> (k % 9)) & 1:
					bad = bad or (i * 32 + q * 2 + k // 9)
	if bad is not None:
		err(f"DP8KC {cname}: contents differ at 9-bit word {bad}")
	for s, width in (("A", num(par.get("DATA_WIDTH_A", "9"))), ("B", num(par.get("DATA_WIDTH_B", "9")))):
		# chip selects: both sides have the decode 000 (machxo_vlog.py refuses others), so the pins themselves are compared
		if plain(par.get("CSDECODE_" + s), "0b000").removeprefix("0b").strip("0"):
			err(f"DP8KC {cname}: non-zero CSDECODE_{s} not covered")
		for i in range(3):
			gold_out(f"{bb}CS{s}{i}", con.get(f"CS{s}{i}", ["0"])[0])
			gate_out[f"{bb}CS{s}{i}"] = pin_expr(pins, f"CS{s}{i}")
		low = {"18": 4, "9": 3, "4": 2, "2": 1, "1": 0}.get(width)
		if low is None:
			err(f"DP8KC {cname}: width {width} not covered")
			low = 0
		used = list(range(low, 13)) + ([0, 1] if pdp and s == "A" else [])	# low address bits have no function in a wide mode, ADA[1:0] are byte enables in PDP
		for i in used:
			gold_out(f"{bb}AD{s}{i}", con.get(f"AD{s}{i}", ["0"])[0])
			gate_out[f"{bb}AD{s}{i}"] = pin_expr(pins, f"AD{s}{i}")
		for i in range(9):
			gold_out(f"{bb}DI{s}{i}", con.get(f"DI{s}{i}", ["0"])[0])
			gate_out[f"{bb}DI{s}{i}"] = pin_expr(pins, f"DI{s}{i}")
		for ctl in ("CLK", "WE", "RST", "CE", "OCE"):
			pin = ctl + s
			if pdp and (ctl == "WE" or pin == "OCEA"):	# no function in PDP mode
				continue
			gv = con.get(pin, ["0"])[0]
			mux = plain(par.get(pin + "MUX"), pin)
			gold_out(bb + pin, mux if mux in ("0", "1") else gold_not(gv) if mux == "INV" else gv)
			gate_out[bb + pin] = ebr_mux(pin_expr(pins, pin), h.get(pin + "MUX", pin))
	for pin in EBR_OUT:
		b = con.get(pin)
		if b:
			cut_in[bb + pin] = b[0]
		if pin in pins:
			gate_in.add(bb + pin)
			gate_assign.append(f"assign {clean(final(pins[pin]))} = {clean(bb + pin)};")
# FIFO8KB: the EBR in FIFO mode on the DP8KC pins below (the vendor flow's, nextpnr patch 0014); settings compared, every pin cut out.
# A constant chip select, ORE high or FULLI / EMPTYI / RPRST low stays unrouted (the vendor flow): no pin to compare, the model reads
# such a chip select as matching its decode and ORE as 1
FIFO_PIN = {**{f"DI{i}": f"DIA{i}" for i in range(9)}, **{f"DI{i + 9}": f"DIB{i}" for i in range(9)},
	**{f"DO{i}": f"DOB{i}" for i in range(9)}, **{f"DO{i + 9}": f"DOA{i}" for i in range(9)},
	"CSW0": "CSA0", "CSW1": "CSA1", "CSR0": "CSB0", "CSR1": "CSB1", "FULLI": "CSA2", "EMPTYI": "CSB2", "CLKW": "CLKA", "CLKR": "CLKB",
	"WE": "CEA", "RE": "CEB", "ORE": "OCEB", "RST": "RSTA", "RPRST": "RSTB", "EF": "EF", "FF": "FF", "AEF": "AE", "AFF": "AF"}
FIFO_OUT = {g for g in FIFO_PIN if g.startswith("DO") or g in ("EF", "FF", "AEF", "AFF")}
for cname, c in list(gold_cells.items()):
	if c["type"] != "FIFO8KB":
		continue
	del gold_cells[cname]
	m = re.fullmatch(r"X(\d+)/Y(\d+)/(\w+)", bel_of.get(cname, ""))
	inst = m and f"R{m.group(2)}C{m.group(1)}_{m.group(3)}"
	h, pins = hard.get(inst), hard_pair.get(inst, {})
	if h is None or h.get("MODE") != "FIFO8KB":
		err(f"FIFO8KB {cname}: no EBR in FIFO mode at {inst} in the bitstream")
		continue
	pairs_seen.add(inst)
	stats["ebr"] += 1
	bb = f"bb.{cname}."
	par, con = c["parameters"], c["connections"]
	cmp_ = [(n, num(par.get(n, "18")), h[n].strip()) for n in ("DATA_WIDTH_W", "DATA_WIDTH_R")]
	cmp_.append(("REGMODE", plain(par.get("REGMODE"), "NOREG"), h["REGMODE_B"]))
	for n, w in (("CSDECODE_W", 2), ("CSDECODE_R", 2), ("AEPOINTER", 14), ("AFPOINTER", 14), ("FULLPOINTER", 14)):
		a = plain(par.get(n), "0b" + "0" * w).removeprefix("0b").zfill(w)
		cmp_.append((n, a, h[n].removeprefix("0b").zfill(w)))
	for n, a, b in cmp_:
		if a != b:
			err(f"FIFO8KB {cname}: {n} {a} in the netlist, {b} in the bitstream")
	for g, pin in FIFO_PIN.items():
		if g in FIFO_OUT:
			b = con.get(g)
			if b:
				cut_in[bb + pin] = b[0]
			if pin in pins:
				gate_in.add(bb + pin)
				gate_assign.append(f"assign {clean(final(pins[pin]))} = {clean(bb + pin)};")
			continue
		gv = con.get(g, ["0"])[0]
		if pin not in pins and ((g.startswith("CS") and gv in ("0", "1")) or (g == "ORE" and gv == "1")):
			continue
		gold_out(bb + pin, gv)
		mux = h.get(pin + "MUX", pin)
		gate_out[bb + pin] = ebr_mux(pin_expr(pins, pin), mux) if pin[:-1] in ("CLK", "RST", "CE", "OCE") else pin_expr(pins, pin)

for inst in hard_pair:
	if inst not in pairs_seen and inst in hard:
		err(f"EBR {inst}: in the bitstream, not in the netlist")

# ---- oscillator, PLL, clock mux, global reset: found by their place, or by type where there is only one
stats["hard"] = 0
cut_seen = set()
for cname, c in list(gold_cells.items()):
	if c["type"] not in CUT:
		continue
	del gold_cells[cname]
	mod, ins, outs, settings = CUT[c["type"]]
	m = re.fullmatch(r"X(\d+)/Y(\d+)/(\w+)", bel_of.get(cname, ""))
	here = [x for x in insts if x[0] == mod and (m is None or x[1] == f"R{m.group(2)}C{m.group(1)}_{m.group(3)}")]
	if len(here) != 1:
		err(f"{c['type']} {cname}: {len(here)} matching cells in the bitstream")
		continue
	_, inst, params, pins = here[0]
	cut_seen.add(inst)
	stats["hard"] += 1
	bb = f"bb.{cname}."
	con, par = c["connections"], c["parameters"]
	for s in settings:
		if s in par and num(par[s]) != params.get(s, "").strip('"'):
			err(f"{c['type']} {cname}: {s} {num(par[s])} in the netlist, {params.get(s, 'not set')} in the bitstream")
	if c["type"] in ("EFB", "EFBB"):	# the register image of the netlist's parameters against the bitstream's
		gp = {k: num(v) for k, v in par.items()}
		gp["_SPIMCSN"] = sum(1 << k for k in range(8) if con.get(f"SPIMCSN{k}"))	# the master's chip selects in use
		gi, bi = machxo_efb.encode(gp), machxo_efb.encode(params)
		if gi != bi:
			err(f"{c['type']} {cname}: register image {({hex(k): bytes(v).hex() for k, v in gi.items()})} in the netlist, "
				f"{({hex(k): bytes(v).hex() for k, v in bi.items()})} in the bitstream")
	if c["type"] == "GSR" and sv(params, "GSRMODE", "ACTIVE_LOW") != "ACTIVE_LOW":
		err(f"GSR {cname}: GSRMODE {sv(params, 'GSRMODE', '')} in the bitstream")
	for pin in ins:
		if con.get(pin):	# an empty connection (".CLKFB()") is an open pin
			gold_out(bb + pin, con[pin][0])
			gate_out[bb + pin] = pin_expr(pins, pin)
		elif pin in pins:
			err(f"{c['type']} {cname}: {pin} is open in the netlist, routed in the bitstream")
	for pin in outs:
		if con.get(pin):
			cut_in[bb + pin] = con[pin][0]
		if pin in pins:
			gate_in.add(bb + pin)
			gate_assign.append(f"assign {clean(final(pins[pin]))} = {clean(bb + pin)};")
for typ, inst, params, pins in insts:
	if typ in [v[0] for v in CUT.values()] and inst not in cut_seen:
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
for scalar in cut_out:
	if scalar not in port_bits:
		continue
	d_tok, t_tok = pad_src(scalar)
	if d_tok:	# the output register's pin, when the pad takes its data from there
		gate_ports_out[scalar] = clean(final(d_tok))
	if t_tok:
		err(f"output {scalar}: has an enable in the bitstream, none in the netlist")
for scalar, b in port_bits.items():
	if b[0] == "output" and scalar in cut_out and scalar not in gate_ports_out:
		err(f"output {scalar}: not driven in the bitstream")	# a constant output has a route from a LUT on these parts
for name in sorted(set(gate_out) - set(cut_out)):
	del gate_out[name]	# undefined on the Yosys side (x), or settled statically above
for name in cut_out:
	if name not in gate_out and name not in gate_ports_out:
		err(f"{name}: no driver on the bitstream side")

# gold.json
gports = {}
for name, b in cut_in.items():
	gports[name] = {"direction": "input", "bits": [b]}
for name in gate_in - set(cut_in):	# only the bitstream uses it: an input of nothing on the Yosys side
	gports[name] = {"direction": "input", "bits": [new_bit()]}
for name, b in cut_out.items():
	gports[name] = {"direction": "output", "bits": [b]}
gold["ports"] = gports
gold["cells"] = gold_cells
nn = dict(gold["netnames"])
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
v = [f"module {top}("]
v.append(",\n".join("\t" + clean(n) for n in sorted(in_names | out_names)))
v.append(");")
v += [f"input {clean(n)};" for n in sorted(in_names)]
v += [f"output {clean(n)};" for n in sorted(out_names)]
declared = set(in_names | out_names)
wires = set()
for inst, params, p, mode in gate_slices:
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
		v.append(f"assign {clean(name)} = {expr};")
SLICE_IN = "A0 B0 C0 D0 A1 B1 C1 D1 M0 M1 FCI FXA FXB CLK LSR CE DI0 DI1 WD0 WD1 WAD0 WAD1 WAD2 WAD3 WRE WCK".split()
for inst, params, p, mode in gate_slices:
	if mode == "DPRAM":
		params = dict(params, MODE='"LOGIC"')	# the RAM itself is cut out above
	if mode == "RAMW":
		params = dict(params, MODE='"LOGIC"')	# its LUTs are not read
	conns = [f".{k}({clean(final(t))})" for k, t in p.items()]
	conns += [f".{k}(1'b{1 if k == 'CE' else 0})" for k in SLICE_IN if k not in p]	# what an unrouted input reads
	plist = ", ".join(f".{k}({x})" for k, x in params.items())
	v.append(f"MACHXO_SLICE #({plist}) \\{inst}  ({', '.join(conns)});")
v.append("endmodule")
open(os.path.join(out, "gate.v"), "w").write("\n".join(v) + "\n")

res = "gate nets %d, named %d, ambiguous %d; %d flip-flops, %d RAM bits, %d EBR, %d other hard cells, %d IO registers, %d latches, %d pads with an enable or a mux" % (len(names), len(alias), ambiguous, stats["ff"], stats["ram"], stats["ebr"], stats["hard"], stats["iol"], stats["latch"], len(pad_drive))
print(("STATIC ok " + res) if not errors else ("STATIC FAIL " + "; ".join(errors[:8]) + f" ({len(errors)} errors; {res})"))

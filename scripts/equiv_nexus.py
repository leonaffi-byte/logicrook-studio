#!/usr/bin/env python3
# equiv_nexus.py <synth.json> <gate_raw.v> <routed.json> <top> <gate dir> <out dir> [ignored outputs]   (Nexus formal check, scripts/equiv_nexus.sh) prepares the Yosys netlist and the
# decompiled bitstream for Yosys's equiv passes: writes <out dir>/gold.json and gate.v with equal port lists, and compares here what the passes cannot see.
#  - Nets: every net of the bitstream is named after the net of nextpnr's routed netlist (--write) that covers the same wire; that name, "n.<net>", is also put on the Yosys netlist's bit.
#    equiv_make pairs equal names. Names only steer the proof: a wrong name makes it fail.
#  - Hard cells (DP16K, PDP16K, PDPSC16K, DPSC512K, MULT9X9, MULT18X18, MULT18X36, MULT36X36, MULTPREADD*, MULTADDSUB18X18, MULTADDSUB9X9WIDE) are cut out on both sides: outputs become module inputs "bb.<cell>.<pin>", the signal each input pin sees (inversion muxes, floating
#    pins as high) a module output of that name, proven equal. Settings and contents are compared here. Which cell is which comes from the outputs' net names; a pin moved shows up as
#    a failed proof or an error here. A hard cell with no output read in the bitstream is reported, not compared.
#  - A PLL is cut the same way, pins through nextpnr's renames; every setting decoded from the bitstream is compared with the netlist's or nextpnr's default.
#  - The clock switch (DCS) is cut the same way, its mode compared (the library's default GND when the netlist sets none).
#  - A clock gate (DCC) with a live enable is cut the same way; one with its enable constant high is a buffer, as the bitstream passes the clock there.
#  - LUT RAM (DPR16X4) is cut the same way, one LUT per bit: read address on the LUT pins in nextpnr's order, write signals through the RAM write slice.
#  - Flip-flops: the clock each one sees becomes a module output "ctl.<Q net>.CLK", since the proof has no notion of clocks. Every flip-flop must have its partner on the other side.
# Prints "STATIC ok ..." or "STATIC FAIL ...".
import json, os, re, sys
from nexus_pll_tables import PLL_WORDS, PLL_DEFAULTS

synth, raw_v, routed, top, gate_dir, out = sys.argv[1:7]
ignored = set(sys.argv[7:])
errors = []
err = errors.append
FFS = {"FD1P3BX": "PD", "FD1P3DX": "CD", "FD1P3IX": "CD", "FD1P3JX": "PD"}
SOFT = {"LUT4", "CCU2", "WIDEFN9", "INV", "IB", "OB", "VHI", "VLO"} | set(FFS)
EBRS = {"DP16K", "PDP16K", "PDPSC16K"}
# large RAM (tools/nexus_vlog.py emit_lram), as nextpnr's pack_lram puts each primitive on the block: bitstream pin -> netlist pin, pins that must be constant,
# chip selects (the decoder takes them tied high only). A pin in none of these does not reach an output the netlist reads (port B in SP512K: no model).
LRAMS = {
	"DPSC512K": dict(pins={p: p for p in "CLK CEA CEB WEA WEB RSTA RSTB ADA ADB DIA DIB BENA_N BENB_N DOA DOB".split()}, const={}, cs=("CSA", "CSB"), sp="DISABLE",
		outreg=("OUTREG_A", "OUTREG_B")),
	"SP512K": dict(pins=dict(CLK="CLK", CEA="CE", WEA="WE", RSTA="RSTOUT", ADA="AD", DIA="DI", BENA_N="BYTEEN_N", DOA="DO"), const={}, cs=("CS",), sp="ENABLE", outreg=("OUTREG",)),
	"PDPSC512K": dict(pins=dict(CLK="CLK", CEA="CEW", CEB="CER", WEA="WE", RSTB="RSTR", ADA="ADW", ADB="ADR", DIA="DI", BENA_N="BYTEEN_N", DOB="DO"), const=dict(WEB="0"),
		cs=("CSW", "CSR"), sp="DISABLE", outreg=("OUTREG",))}

# ---- input
j = json.load(open(synth))
gold = j["modules"][top]
for n in [n for n, c in gold["cells"].items() if c["type"] == "$scopeinfo"]:
	del gold["cells"][n]
types = {}
for c in gold["cells"].values():
	types[c["type"]] = types.get(c["type"], 0) + 1
TRIPADS = {"BB": "B", "BBPD": "B", "BBPU": "B", "OBZ": "O"}	# tristate pad cells and their pad pin; pulls are electrical, not compared
tristate = [t for t in types if t.startswith("TRI")]
if tristate:
	print(f"STATIC FAIL tristate pads are not checked: {tristate}")
	sys.exit(0)
MULTS = {"NX_MULT9X9": ("MULT9X9", 9, 9, (("", 0, 0),), 1), "NX_MULT18X18": ("MULT18X18", 18, 18, (("", 0, 0),), 2),
	"NX_MULTPREADD9X9": ("MULTPREADD9X9", 9, 9, (("", 0, 0),), 1), "NX_MULTPREADD18X18": ("MULTPREADD18X18", 18, 18, (("", 0, 0),), 2), "NX_MULT18X36": ("MULT18X36", 18, 36, (("0", 0, 0), ("1", 0, 18)), 3),
	"NX_MULT36X36": ("MULT36X36", 36, 36, (("0", 0, 0), ("1", 0, 18), ("2", 18, 0), ("3", 18, 18)), 4)}	# gate cell: netlist cell, A and B widths, lanes (suffix, A and B offsets), REG18 outputs
# the accumulator macros (tools/nexus_vlog.py emit_acc): the lanes and their REG18 cells (the pipeline register) and the ACC54, as nextpnr's pack_dsps sets them
ACCS = {"NX_MULTADDSUB18X18": "MULTADDSUB18X18", "NX_MULTADDSUB9X9WIDE": "MULTADDSUB9X9WIDE"}
GOLD_MULTS = {v[0] for v in MULTS.values()} | set(ACCS.values())
unknown = [t for t in types if t not in SOFT and t not in EBRS and t not in LRAMS and t != "DCS" and t not in TRIPADS and t not in GOLD_MULTS and t not in ("DPR16X4", "DCC", "PLL", "OSCA")]
if unknown:
	print(f"STATIC FAIL cells with no model here: {unknown}")
	sys.exit(0)

name2bit = {}
for name, ni in gold["netnames"].items():
	off = ni.get("offset", 0)
	bits = ni["bits"]
	for i, b in enumerate(bits):
		if not isinstance(b, int):
			continue
		name2bit.setdefault(f"{name}[{i + off}]", b)
		if len(bits) == 1:
			name2bit.setdefault(name, b)

r = json.load(open(routed))["modules"]
rnet = r[next(iter(r))]
wire2net = {}
for name, ni in rnet["netnames"].items():
	a = ni.get("attributes", {}).get("ROUTING")
	if not a:
		continue
	for i, tok in enumerate(a.split(";")):
		if i % 3 == 0 and tok:
			m = re.match(r"X(\d+)/Y(\d+)/(.*)", tok)
			if m:
				wire2net[f"R{m.group(2)}C{m.group(1)}_{m.group(3)}"] = name


# ---- the gate netlist
def split_pins(s):
	out, i = {}, 0
	while i < len(s):
		if s[i] != ".":
			i += 1
			continue
		k = s.index("(", i)
		pin = s[i + 1:k]
		depth, e = 1, k + 1
		while depth:
			depth += {"(": 1, ")": -1}.get(s[e], 0)
			e += 1
		out[pin] = s[k + 1:e - 1].strip()
		i = e
	return out


def bus(v):
	"""a pin value as a list, index 0 first"""
	if v.startswith("{"):
		return [x.strip() for x in v[1:-1].split(",")][::-1]
	return [v.strip()]


lines = open(raw_v).read().split("\n")
assigns, insts = [], []
inputs, outputs = [], []
for l in lines:
	m = re.match(r"\s*(input|output) wire \\(\S+)", l)
	if m:
		(inputs if m.group(1) == "input" else outputs).append(m.group(2))
	elif l.startswith("assign "):
		assigns.append(l)
	elif l.startswith("NX_"):
		m = re.fullmatch(r"(NX_\w+) #\((.*?)\) \\(\S+)\s+\((.*)\);", l)
		if not m:
			print(f"STATIC FAIL line not understood: {l[:100]}")
			sys.exit(0)
		pars = dict((a, b.strip('"')) for a, b in re.findall(r'\.(\w+)\(("[^"]*"|[^)]*)\)', m.group(2)))
		insts.append(dict(type=m.group(1), par=pars, name=m.group(3), pin=split_pins(m.group(4))))
pad_alias = {}	# pad port -> the net on it, for pad-driven names


def wn(tok):
	"""wire token of a pin value without backslash, or None for constant, or inverted"""
	m = re.fullmatch(r"\\(\S+)\s*", tok)
	return m.group(1) if m else None


used_names = {}
def rename_of(w):
	"""the name of a gate wire: the routed net's, when the Yosys netlist has the same net"""
	n = wire2net.get(w)
	if n is not None and n in name2bit:
		return "n." + n
	return w


def rn(tok):
	return re.sub(r"\\(\S+)\s*", lambda m: "\\" + (rename_of(m.group(1)) if not m.group(1).endswith(("$O", "$I")) else m.group(1)) + " ", tok)


# ---- gold's view of the cells: which cell has which output bit
gold_out = {}
for cn, c in gold["cells"].items():
	t = c["type"]
	pins = []
	if t in EBRS:
		pins = ["DO"] if t != "DP16K" else ["DOA", "DOB"]
	elif t in LRAMS:
		pins = [g for p, g in LRAMS[t]["pins"].items() if p.startswith("DO")]
	elif t in GOLD_MULTS:
		pins = ["Z"]
	elif t == "DPR16X4":
		pins = ["DO"]
	elif t == "DCC":
		pins = ["CLKO"]
	elif t == "DCS":
		pins = ["DCSOUT"]
	elif t in ("PLL", "OSCA"):
		pins = [p for p, d in c.get("port_directions", {}).items() if d == "output"]
	elif t in FFS:
		pins = ["Q"]
	for p in pins:
		for i, b in enumerate(c["connections"].get(p, [])):
			if isinstance(b, int):
				gold_out[b] = (cn, p, i)


def gold_owner(w):
	"""gold's cell, pin, index for a gate output wire"""
	n = wire2net.get(w)
	if n is None or n not in name2bit:
		return None
	return gold_out.get(name2bit[n])


extra_gold_in, extra_gold_out = {}, {}	# port name -> bit
gate_in, gate_out = {}, {}	# port name -> Verilog expression (gate input: the wire it drives)
remove_gold = set()
stat = dict(ff=0, ebr=0, lram=0, mult=0, lutram=0, ctl=0, dcc=0, pll=0, osc=0)

# OSCA as nextpnr's write_osc writes it: the value when the netlist sets none, or None when nextpnr writes nothing then. HF_SED_SEC_DIV is always 1
OSC_DEF = dict(HF_OSC_EN="ENABLED", HF_FABRIC_EN=None, HFDIV_FABRIC_EN="ENABLED", LF_FABRIC_EN=None, LF_OUTPUT_EN=None, DTR_EN="ENABLED", DEBUG_N="DISABLED")
OSC_OUTS = {"HFCLKOUT", "LFCLKOUT", "HFCLKCFG", "HFSDCOUT"}


# PLL: the bel's pin names against the primitive's (nextpnr pack.cc renames), buses by index
PLL_PIN = dict(CIBDIR="DIR", CIBLDREG="LOADREG", CIBROT="DYNROTATE", LMMIRESETN="LMMIRESET_N", LMMIWRRDN="LMMIWRRD_N", PLLPDN="PLLPOWERDOWN_N",
	INTFBK0="INTFBKOP", INTFBK1="INTFBKOS", INTFBK2="INTFBKOS2", INTFBK3="INTFBKOS3", INTFBK4="INTFBKOS4", INTFBK5="INTFBKOS5")
PLL_BUS = dict(CIBDSEL="DIRSEL", LMMIOFFSET="LMMIOFFSET", LMMIWDATA="LMMIWDATA", LMMIRDATA="LMMIRDATA", GRAYTEST="GRAYTEST", BINTEST="BINTEST", GRAYACT="GRAYACT", BINACT="BINACT")


PLL_OUTS = set("CLKOP CLKOS CLKOS2 CLKOS3 CLKOS4 CLKOS5 CLKOUTDL INTFBK0 INTFBK1 INTFBK2 INTFBK3 INTFBK4 INTFBK5 INTLOCK LEGRDYN LMMIRDATAVALID LMMIREADY LOCK "
	"PFDDN PFDUP REFDETLOS REFMUXCK REGQA REGQB REGQB1".split()) | {f"LMMIRDATA{i}" for i in range(8)}


def pll_pin(p):
	m = re.fullmatch(r"([A-Z]+)(\d)", p)
	if m and m.group(1) in PLL_BUS:
		return PLL_BUS[m.group(1)], int(m.group(2))
	return PLL_PIN.get(p, p), 0


def lattice_int(v):
	v = str(v).strip()
	return int(v[2:], 2) if v.startswith("0b") else int(v[2:], 16) if v.startswith("0x") else int(v)
next_bit = [max([b for ni in gold["netnames"].values() for b in ni["bits"] if isinstance(b, int)] + [1]) + 1]


def gold_val(b):
	"""a connection bit as a new bit when it is a constant: gold port lists hold bit numbers"""
	if isinstance(b, int):
		return b
	nb = next_bit[0]
	next_bit[0] += 1
	gold["cells"][f"$const${nb}"] = dict(hide_name=1, type="$pos", parameters=dict(A_SIGNED="0", A_WIDTH="1", Y_WIDTH="1"), attributes={},
		port_directions=dict(A="input", Y="output"), connections=dict(A=[b], Y=[nb]))
	return nb


def pair_in(cell, pin, gold_bit, gate_tok):
	"""a pin the two sides must drive alike"""
	if gold_bit == "x":
		return
	name = f"bb.{cell}.{pin}"
	extra_gold_out[name] = gold_val(gold_bit)
	gate_out[name] = gate_tok


def pair_out(cell, pin, gold_bit, gate_wire):
	"""an output of a cut cell: a module input on both sides"""
	name = f"bb.{cell}.{pin}"
	if isinstance(gold_bit, int):
		extra_gold_in[name] = gold_bit
	gate_in[name] = gate_wire


def gpin(c, p, i=0):
	v = c["connections"].get(p)
	return "x" if not v or i >= len(v) else v[i]


def compare_par(cn, what, g, a):
	if g != a:
		err(f"{cn}: {what}: netlist {g}, bitstream {a}")


def par(c, k, d=""):
	v = c["parameters"].get(k, d)
	return v.strip() if isinstance(v, str) else v


def initval(v):
	"""an INITVAL parameter as a number: "0x<hex>" as Yosys' memory mapping writes it, or a binary string (most significant bit first)"""
	v = str(v).replace(" ", "")
	if not v:
		return 0
	if v.lower().startswith("0x"):
		return int(v[2:], 16)
	return int(v.replace("x", "0"), 2)


# tristate pads: the pad cell is cut. Its data and enable must equal the bitstream's (tools/nexus_vlog.py: "<pad>$I", "<pad>$T", no $T when always driven),
# a bidirectional pad's read-back ("<pad>$O") is an input on both sides; the top port on the pad goes
bit2pad = {}
for pname, pi in gold["ports"].items():
	for i, b in enumerate(pi["bits"]):
		bit2pad[b] = pname if len(pi["bits"]) == 1 else f"{pname}[{i}]"
cut_ports, cut_pads = set(), set()
for cn, c in list(gold["cells"].items()):
	pp = TRIPADS.get(c["type"])
	if pp is None:
		continue
	pad = bit2pad.get(gpin(c, pp))
	if pad is None:
		err(f"pad cell {cn}: its pad pin is on no top port")
		continue
	if pad + "$I" not in outputs:
		err(f"pad {pad} (with an enable): no pad in the bitstream")
		continue
	remove_gold.add(cn)
	cut_pads.add(pad)
	cut_ports.add(pad.split("[")[0])
	stat["tri"] = stat.get("tri", 0) + 1
	pair_in(cn, "I", gpin(c, "I"), f"\\{pad}$I ")
	pair_in(cn, "T", gpin(c, "T"), f"\\{pad}$T " if pad + "$T" in outputs else "1'b0")
	if pp == "B":
		g = gpin(c, "O")
		if g == "x":
			g = next_bit[0]
			next_bit[0] += 1
		if pad + "$O" not in inputs:
			err(f"pad {pad}: the netlist reads it back, the bitstream's pad is not bidirectional")
		else:
			pair_out(cn, "O", g, f"\\{pad}$O ")
for p in cut_ports:
	if any(bit2pad[b] not in cut_pads for b in gold["ports"][p]["bits"]):
		err(f"port {p}: only some of its bits have a pad cell with an enable")
	del gold["ports"][p]

gate_lines = []
gold_seen_ff = set()
matched_hard = set()
for inst in insts:
	t, P = inst["type"], inst["pin"]
	if t == "NX_FF":
		q = wn(P["Q"])
		own = gold_owner(q)
		if own is None or gold["cells"][own[0]]["type"] not in FFS:
			err(f"flip-flop {inst['name']} ({wire2net.get(q, q)}): no flip-flop drives this net in the netlist")
		else:
			gold_seen_ff.add(own[0])
			c = gold["cells"][own[0]]
			n = wire2net[q]
			name = f"ctl.{n}.CLK"
			extra_gold_out[name] = gold_val(gpin(c, "CK"))
			gate_out[name] = rn(P["CLK"])
			stat["ctl"] += 1
		stat["ff"] += 1
		inst_line = "NX_FF #(" + ", ".join(f'.{k}("{v}")' for k, v in inst["par"].items()) + f") \\{inst['name']}  (" + ", ".join(f".{k}({rn(v)})" for k, v in P.items()) + ");"
		gate_lines.append(inst_line)
	elif t == "NX_COMB" and inst["par"].get("MODE") != "DPRAM":
		pars = ", ".join((f'.{k}("{v}")' if k in ("MODE", "INJECT") else f".{k}({v})") for k, v in inst["par"].items())
		gate_lines.append(f"NX_COMB #({pars}) \\{inst['name']}  (" + ", ".join(f".{k}({rn(v)})" for k, v in P.items()) + ");")
	elif t == "NX_COMB":
		# a LUT RAM bit: DO of a DPR16X4. Read address in the order of nextpnr's pack_lutram: K0 RAD0..3 on D, B, C, A; K1 on C, B, D, A.
		f = wn(P["F"])
		own = gold_owner(f)
		if own is None or gold["cells"][own[0]]["type"] != "DPR16X4":
			err(f"LUT RAM bit {inst['name']}: its output is no DO of a DPR16X4")
			continue
		cn, _, i = own
		c = gold["cells"][cn]
		remove_gold.add(cn)
		stat["lutram"] += 1
		k = int(inst["par"]["K"])
		iv = str(c["parameters"].get("INITVAL", "0x0")).strip()
		init = int(iv, 16) if iv.lower().startswith("0x") else int(iv, 2)
		tag = f"{cn}.{i}"
		pair_out(tag, "DO", gpin(c, "DO", i), rn(P["F"]))
		order = ("D", "B", "C", "A") if k == 0 else ("C", "B", "D", "A")
		for a, pin in enumerate(order):
			pair_in(tag, f"RAD{a}", gpin(c, "RAD", a), rn(P[pin]))
		for a in range(4):
			pair_in(tag, f"WAD{a}", gpin(c, "WAD", a), rn(P[f"WAD{a}"]))
		pair_in(tag, "DI", gpin(c, "DI", i), rn(P["WDI"]))
		pair_in(tag, "WCK", gpin(c, "WCK"), rn(P["WCK"]))
		pair_in(tag, "WRE", gpin(c, "WRE"), rn(P["WRE"]))
		if k == 0 and "OFX" in P:
			gate_lines.append(f"assign {rn(P['OFX'])} = {rn(P['SEL'])} ? {rn(P['F1'])} : {rn(P['F'])};")
		# contents: word w, bit i of INITVAL at the LUT address that a read of w reaches through the pin order above
		lut = int(inst["par"]["INIT"].replace("16'h", ""), 16) if "h" in inst["par"]["INIT"] else int(inst["par"]["INIT"].replace("16'b", ""), 2)
		for w in range(16):
			pinval = {pin: (w >> a) & 1 for a, pin in enumerate(order)}
			la = pinval["A"] | pinval["B"] << 1 | pinval["C"] << 2 | pinval["D"] << 3
			if (lut >> la) & 1 != (init >> (4 * w + i)) & 1:
				err(f"LUT RAM {tag}: start contents differ at word {w}")
				break
	elif t == "NX_EBR":
		do = [("DOA", i, x) for i, x in enumerate(bus(P["DOA"]))] + [("DOB", i, x) for i, x in enumerate(bus(P["DOB"]))]
		owners = {}
		for pin, i, x in do:
			o = gold_owner(wn(x))
			if o is not None and gold["cells"][o[0]]["type"] in EBRS:
				owners[(pin, i)] = o
		cells = {o[0] for o in owners.values()}
		if len(cells) != 1:
			err(f"EBR {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["ebr"] += 1
		ct = c["type"]
		for pin, i, x in do:
			if ct == "DP16K":
				gp, gi = pin, i
			else:
				gp, gi = "DO", (i if pin == "DOB" else i + 18)
			o = owners.get((pin, i))
			if o is not None and o != (cn, gp, gi):
				err(f"EBR {cn}: {pin}[{i}] carries {o[1]}[{o[2]}], expected {gp}[{gi}]")
			pair_out(cn, f"{pin}.{i}", gpin(c, gp, gi), rn(x))
		compare_par(cn, "mode", ct, inst["par"]["MODE"])
		if ct == "DP16K":
			m = dict(DIA=("DIA", 0), DIB=("DIB", 0), ADA=("ADA", 0), ADB=("ADB", 0), CSA=("CSA", 0), CSB=("CSB", 0))
			one = dict(CLKA="CLKA", CLKB="CLKB", CEA="CEA", CEB="CEB", WEA="WEA", WEB="WEB", RSTA="RSTA", RSTB="RSTB")
			pa = dict(WIDTH_A="DATA_WIDTH_A", WIDTH_B="DATA_WIDTH_B", RESET_A="RESETMODE_A", RESET_B="RESETMODE_B", OUTREG_A="OUTREG_A", OUTREG_B="OUTREG_B")
			rel = dict(RELEASE_A="ASYNC_RST_RELEASE_A", RELEASE_B="ASYNC_RST_RELEASE_B")
			csa, csb = "CSDECODE_A", "CSDECODE_B"
		else:
			m = dict(DIA=("DI", 0), DIB=("DI", 18), ADA=("ADW", 0), ADB=("ADR", 0), CSA=("CSW", 0), CSB=("CSR", 0))
			clk = ("CLK", "CLK") if ct == "PDPSC16K" else ("CLKW", "CLKR")
			one = dict(CLKA=clk[0], CLKB=clk[1], CEA="CEW", CEB="CER", RSTA="RST", RSTB="RST")
			pa = dict(WIDTH_A="DATA_WIDTH_W", WIDTH_B="DATA_WIDTH_R", RESET_A="RESETMODE", RESET_B="RESETMODE", OUTREG_A="OUTREG", OUTREG_B="OUTREG")
			rel = dict(RELEASE_A="ASYNC_RST_RELEASE", RELEASE_B="ASYNC_RST_RELEASE")
			csa, csb = "CSDECODE_W", "CSDECODE_R"
			# nextpnr: WEAMUX 1, the write port is enabled by CEW alone; WEB unused
			pair_in(cn, "WEA", "1", rn(P["WEA"]))
		for pin, (gp, off) in m.items():
			for i, x in enumerate(bus(P[pin])):
				pair_in(cn, f"{pin}.{i}", gpin(c, gp, off + i), rn(x))
		for pin, gp in one.items():
			pair_in(cn, pin, gpin(c, gp), rn(P[pin]))
		for a, g in pa.items():
			compare_par(cn, a, par(c, g), inst["par"][a])
		for a, g in rel.items():	# the library's default when the netlist leaves it out
			compare_par(cn, g, par(c, g, "SYNC") or "SYNC", inst["par"][a])
		for a, g in (("CSDECODE_A", csa), ("CSDECODE_B", csb)):
			val = int(par(c, g, "111"), 2)
			got = int(re.sub(r"3'd", "", inst["par"][a]))
			compare_par(cn, g + " (inverted in the bitstream)", val ^ 7, got)
		# contents: 64 words of 320 bits, nine data bits in every ten
		memf = os.path.join(gate_dir, inst["par"]["INITFILE"])
		mem = [int(x, 16) for x in open(memf).read().split()]
		want = [0] * 2048
		for i in range(64):
			v = initval(par(c, "INITVAL_%02X" % i, ""))
			for pos in range(320):
				if pos % 10 != 9 and (v >> pos) & 1:
					want[i * 32 + pos // 10] |= 1 << (pos % 10)
		if mem != want:
			diff = sum(1 for a, b in zip(mem, want) if a != b)
			err(f"EBR {cn}: {diff} words differ in the start contents")
	elif t == "NX_LRAM":
		do = [("DOA", i, x) for i, x in enumerate(bus(P["DOA"]))] + [("DOB", i, x) for i, x in enumerate(bus(P["DOB"]))]
		owners = {(pin, i): o for pin, i, x in do for o in [gold_owner(wn(x))] if o is not None and gold["cells"][o[0]]["type"] in LRAMS}
		cells = {o[0] for o in owners.values()}
		if len(cells) != 1:
			err(f"LRAM {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		lm = LRAMS[c["type"]]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["lram"] += 1
		for pin, i, x in do:
			gp = lm["pins"].get(pin)
			o = owners.get((pin, i))
			if o is not None and o != (cn, gp, i):
				err(f"LRAM {cn}: {pin}[{i}] carries {o[1]}[{o[2]}]")
			if gp:	# an output the primitive has not (port B of SP512K, port A of PDPSC512K) stays undriven: logic that reads it fails the proof
				pair_out(cn, f"{pin}.{i}", gpin(c, gp, i), rn(x))
		for pin, gp in lm["pins"].items():
			if not pin.startswith("DO"):
				for i, x in enumerate(bus(P[pin])):
					pair_in(cn, f"{pin}.{i}", gpin(c, gp, i), rn(x))
		for pin, v in lm["const"].items():
			pair_in(cn, pin, v, rn(P[pin]))
		for pin in lm["cs"]:	# the decoder takes only a chip select tied high
			for i in range(len(c["connections"].get(pin, []))):
				pair_in(cn, f"{pin}.{i}", gpin(c, pin, i), "1'b1")
		# settings: a parameter the netlist leaves out has the library's default (Yosys' cells_bb_nexus.v)
		compare_par(cn, "RESETMODE", par(c, "RESETMODE", "SYNC") or "SYNC", inst["par"]["RESETMODE"])
		compare_par(cn, "ASYNC_RESET_RELEASE", par(c, "ASYNC_RESET_RELEASE", "SYNC") or "SYNC", inst["par"]["ASYNC_RST_RELEASE"])
		compare_par(cn, "single port (EBR_SP_EN)", lm["sp"], inst["par"]["EBR_SP_EN"])
		for k, lib, fixed in [(k, "NO_REG", "NO_REG") for k in lm["outreg"]] + [("ECC_BYTE_SEL", "ECC_EN", "BYTE_EN"), ("GSR", "ENABLED", "DISABLED")]:
			compare_par(cn, k + " (the decoder models only " + fixed + ")", par(c, k, lib) or lib, fixed)
		# contents: 128 INITVALs of 128 slots of 40 bits, a word in the low 32
		mem = [int(x, 16) for x in open(os.path.join(gate_dir, inst["par"]["INITFILE"])).read().split()]
		want, lost = [0] * 16384, 0
		for i in range(128):
			v = initval(par(c, "INITVAL_%02X" % i, ""))
			for k in range(128):
				want[i * 128 + k] = (v >> (40 * k)) & 0xFFFFFFFF
				lost += ((v >> (40 * k + 32)) & 0xFF) != 0
		if lost:
			err(f"LRAM {cn}: {lost} slots set bits above 32 in the netlist's contents")
		if mem != want:
			diff = sum(1 for a, b in zip(mem, want) if a != b)
			err(f"LRAM {cn}: {diff} words differ in the start contents")
	elif t == "NX_DCS":
		o = gold_owner(wn(P["DCSOUT"]))
		if o is None or gold["cells"][o[0]]["type"] != "DCS":
			err(f"clock switch {inst['name']}: its output is no DCS output in the netlist")
			continue
		cn = o[0]
		c = gold["cells"][cn]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["dcs"] = stat.get("dcs", 0) + 1
		pair_out(cn, "DCSOUT", gpin(c, "DCSOUT"), rn(P["DCSOUT"]))
		for p in ("CLK0", "CLK1", "SEL", "SELFORCE"):
			pair_in(cn, p, gpin(c, p), rn(P[p]))
		compare_par(cn, "DCSMODE", par(c, "DCSMODE", "GND") or "GND", inst["par"]["DCSMODE"])
	elif t == "NX_PLL":
		# cut like the hard cells; every setting the bitstream holds against the netlist's, or nextpnr's default (nexus_pll_tables.py)
		owners = {gold_owner(wn(P[p])) for p in P if wn(P[p]) and not P[p].startswith("1'")} - {None}
		cells = {o[0] for o in owners if gold["cells"][o[0]]["type"] == "PLL"}
		if len(cells) != 1:
			err(f"PLL {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["pll"] += 1
		for p, tok in P.items():
			gp, gi = pll_pin(p)
			# the netlist lists connected ports only: an unconnected one is x (an input is then not compared, an output is a free input on the gate side)
			if p in PLL_OUTS:
				g = gpin(c, gp, gi)
				if g == "x":	# a free input on both sides: logic that reads it in the bitstream has nothing to match in the netlist
					g = next_bit[0]
					next_bit[0] += 1
				pair_out(cn, p, g, rn(tok))
			else:
				pair_in(cn, p, gpin(c, gp, gi), rn(tok))
		for k, v in inst["par"].items():
			raw = c["parameters"].get(k, "")
			# Yosys's JSON: an integer is a string of bits, a string of only 0 and 1 ends in a space
			g = str(int(raw, 2)) if isinstance(raw, str) and re.fullmatch(r"[01]{32,}", raw) else par(c, k)
			if g == "":
				g = PLL_DEFAULTS.get(k)
			if g is None:	# never written by nextpnr: as an untouched block
				if k in PLL_WORDS and v != "0":
					err(f"PLL {cn}: {k} is {v} in the bitstream, which nextpnr never writes")
				continue
			if k in PLL_WORDS:
				try:
					ok = lattice_int(g) == int(v)
				except ValueError:
					ok = False
			else:
				ok = str(g).strip() in v.split("|")
			if not ok:
				err(f"PLL {cn}: {k}: netlist {g}, bitstream {v}")
	elif t == "NX_OSC":
		owners = {gold_owner(wn(P[p])) for p in OSC_OUTS if p in P and wn(P[p])} - {None}
		cells = {o[0] for o in owners if gold["cells"][o[0]]["type"] == "OSCA"}
		if len(cells) != 1:
			err(f"oscillator {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["osc"] += 1
		for p, tok in P.items():
			if p in OSC_OUTS:
				g = gpin(c, p)
				if g == "x":
					g = next_bit[0]
					next_bit[0] += 1
				pair_out(cn, p, g, rn(tok))
			else:
				pair_in(cn, p, gpin(c, p), rn(tok))
		pv = inst["par"]
		for k, d in OSC_DEF.items():
			v = pv[k]
			g = par(c, k) or d
			if g is None:
				if not v.endswith("*"):
					err(f"oscillator {cn}: {k} is set ({v}) in the bitstream, which nextpnr writes only when the netlist does")
			elif v.rstrip("*") != g:
				err(f"oscillator {cn}: {k}: netlist {g}, bitstream {v.rstrip('*')}")
		raw = c["parameters"].get("HF_CLK_DIV", "0")
		div = int(raw, 2) if re.fullmatch(r"[01]{32,}", raw) else lattice_int(raw)
		if int(pv["HF_CLK_DIV"]) != div:
			err(f"oscillator {cn}: HF_CLK_DIV: netlist {div}, bitstream {pv['HF_CLK_DIV']}")
		if pv["HF_SED_SEC_DIV"] != "1":
			err(f"oscillator {cn}: HF_SED_SEC_DIV is {pv['HF_SED_SEC_DIV']}, nextpnr writes 1")
	elif t == "NX_DCC":
		# a clock gate with a live enable: cut like the hard cells. One with its enable high is a wire in the bitstream (below)
		o = gold_owner(wn(P["CLKO"]))
		if o is None or gold["cells"][o[0]]["type"] != "DCC":
			err(f"clock gate {inst['name']}: no DCC drives this net in the netlist")
			continue
		cn = o[0]
		c = gold["cells"][cn]
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["dcc"] += 1
		pair_out(cn, "CLKO", gpin(c, "CLKO"), rn(P["CLKO"]))
		pair_in(cn, "CLKI", gpin(c, "CLKI"), rn(P["CLKI"]))
		pair_in(cn, "CE", gpin(c, "CE"), rn(P["CE"]))
	elif t in MULTS:
		gtype, aw, bw, lanes, nout = MULTS[t]
		z = [(f"Z{j}", i, x) for j in range(nout) for i, x in enumerate(bus(P[f"Z{j}"]))]
		owners = {}
		for pin, i, x in z:
			o = gold_owner(wn(x))
			if o is not None and o[1] == "Z":
				owners[(pin, i)] = o
		cells = {o[0] for o in owners.values()}
		if len(cells) != 1:
			err(f"multiplier {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		if c["type"] != gtype:
			err(f"multiplier {cn}: {c['type']} in the netlist, {t} in the bitstream")
			continue
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["mult"] += 1
		for pin, i, x in z:
			gi = 18 * int(pin[1:]) + i
			o = owners.get((pin, i))
			if o is not None and o != (cn, "Z", gi):
				err(f"multiplier {cn}: {pin}[{i}] carries Z[{o[2]}], expected Z[{gi}]")
			pair_out(cn, f"Z.{gi}", gpin(c, "Z", gi), rn(x))
		rm = par(c, "RESETMODE", "SYNC")
		halves = ("", ) if aw == 9 else ("L", "H")	# MULT9X9: one half, its ports without the letter
		pre = t.startswith("NX_MULTPREADD")	# the pre-adder: C beside B, with its own sign and register
		for sfx, aoff, boff in lanes:
			for h in halves:
				for g, off in (("A", aoff), ("B", boff)) + ((("C", boff), ) if pre else ()):
					off += 9 if h == "H" else 0
					for i, x in enumerate(bus(P[g + h + sfx])):
						pair_in(cn, f"{g}.{off + i}", gpin(c, g, off + i), rn(x))
			# the sign of a lane is its top half's: the operand's sign where that half holds its top bits, else 0 (unsigned)
			hi = halves[-1]
			pair_in(cn, f"SIGNEDA{sfx}", gpin(c, "SIGNEDA") if aoff + 9 * len(halves) == aw else "0", rn(P["SA" + hi + sfx]))
			pair_in(cn, f"SIGNEDB{sfx}", gpin(c, "SIGNEDB") if boff + 9 * len(halves) == bw else "0", rn(P["SB" + hi + sfx]))
			if pre:
				pair_in(cn, "SIGNEDC", gpin(c, "SIGNEDC"), rn(P["SC" + hi]))
			regs = [(par(c, "REGINPUTA", "REGISTER"), "A", "CEA", "RSTA"), (par(c, "REGINPUTB", "REGISTER"), "B", "CEB", "RSTB")]
			if pre:
				regs.append((par(c, "REGINPUTC", "REGISTER"), "C", "CEC", "RSTC"))
			for reg, ab, ce, rst in regs:
				for lane in (ab + h + sfx for h in halves):
					compare_par(cn, "REG" + lane, reg, inst["par"]["REG" + lane])
					if reg == "REGISTER":
						compare_par(cn, "RESET" + lane, rm, inst["par"]["RESET" + lane])
						pair_in(cn, f"CLK{lane}", gpin(c, "CLK"), rn(P[f"CLK{lane}"]))
						pair_in(cn, f"CE{lane}", gpin(c, ce), rn(P[f"CE{lane}"]))
						pair_in(cn, f"RST{lane}", gpin(c, rst), rn(P[f"RST{lane}"]))
		reg = par(c, "REGOUTPUT", "REGISTER")
		for j in range(nout):
			lane = f"O{j}"
			compare_par(cn, "REG" + lane, reg, inst["par"]["REG" + lane])
			if reg == "REGISTER":
				compare_par(cn, "RESET" + lane, rm, inst["par"]["RESET" + lane])
				pair_in(cn, f"CLK{lane}", gpin(c, "CLK"), rn(P[f"CLK{lane}"]))
				pair_in(cn, f"CE{lane}", gpin(c, "CEOUT"), rn(P[f"CE{lane}"]))
				pair_in(cn, f"RST{lane}", gpin(c, "RSTOUT"), rn(P[f"RST{lane}"]))

	elif t in ACCS:
		wide = t.endswith("WIDE")
		z = [(f"Z{j}", i, x) for j in range(2) for i, x in enumerate(bus(P[f"Z{j}"]))]
		owners = {}
		for pin, i, x in z:
			o = gold_owner(wn(x))
			if o is not None and o[1] == "Z":
				owners[(pin, i)] = o
		cells = {o[0] for o in owners.values()}
		if len(cells) != 1:
			err(f"accumulator {inst['name']}: its outputs belong to {sorted(cells)}")
			continue
		cn = cells.pop()
		c = gold["cells"][cn]
		if c["type"] != ACCS[t]:
			err(f"accumulator {cn}: {c['type']} in the netlist, {t} in the bitstream")
			continue
		remove_gold.add(cn)
		matched_hard.add(cn)
		stat["mult"] += 1
		for pin, i, x in z:
			gi = 36 * int(pin[1:]) + i
			o = owners.get((pin, i))
			if o is not None and o != (cn, "Z", gi):
				err(f"accumulator {cn}: {pin}[{i}] carries Z[{o[2]}], expected Z[{gi}]")
			pair_out(cn, f"Z.{gi}", gpin(c, "Z", gi), rn(x))
		rm = par(c, "RESETMODE", "SYNC")
		R = lambda k: par(c, k, "REGISTER")	# Yosys' default; nextpnr's copy_param leaves BYPASS for a parameter the netlist does not set, which then shows here

		def reg(lane, g, ce, rst):
			compare_par(cn, "REG" + lane, g, inst["par"]["REG" + lane])
			if g == "REGISTER":
				compare_par(cn, "RESET" + lane, rm, inst["par"]["RESET" + lane])
				pair_in(cn, f"CLK{lane}", gpin(c, "CLK"), rn(P[f"CLK{lane}"]))
				pair_in(cn, f"CE{lane}", gpin(c, ce), rn(P[f"CE{lane}"]))
				pair_in(cn, f"RST{lane}", gpin(c, rst), rn(P[f"RST{lane}"]))
		for i, x in enumerate(bus(P["C"])):
			pair_in(cn, f"C.{i}", gpin(c, "C", i), rn(x))
		pair_in(cn, "LOADC", gpin(c, "LOADC"), rn(P["LOAD"]))
		pair_in(cn, "SIGNEDI", gpin(c, "SIGNED"), rn(P["SIGNEDI"]))
		# ACC54 registers: the macro's parameter for each stage, as pack_dsps copies them, with their enable and reset
		acc = [("C1", "REGINPUTC", "CEC", "RSTC"), ("C2", "REGPIPELINE", "CEC", "RSTC"), ("AS1", "REGADDSUB", "CECTRL", "RSTCTRL"),
			("AS2", "REGPIPELINE", "CECTRL", "RSTCTRL"), ("LD1", "REGLOADC", "CECTRL", "RSTCTRL"), ("LD2", "REGLOADC2", "CECTRL", "RSTCTRL"), ("OUT", "REGOUTPUT", "CEOUT", "RSTOUT")]
		if wide:
			for k in range(4):
				for g in "AB":
					for i, x in enumerate(bus(P[f"{g}{k}"])):
						pair_in(cn, f"{g}{k}.{i}", gpin(c, f"{g}{k}", i), rn(x))
					pair_in(cn, f"SIGNED{g}{k}", gpin(c, "SIGNED"), rn(P[f"S{g}{k}"]))
					pr = "0" + g + "1" if k < 2 else "2" + g + "3"
					reg(f"{g}{k}", R(f"REGINPUTAB{k}"), f"CE{g}{pr}", f"RST{g}{pr}")
			for i, p in enumerate(("ADDSUB0", "ADDSUB1", "M9ADDSUB0", "M9ADDSUB1")):
				pair_in(cn, p, gpin(c, "ADDSUB", i), rn(P[p]))
			pair_in(cn, "CIN", "0", rn(P["CIN"]))	# no carry in in the macro: the bitstream's must be 0 (its pin shares a CIB wire)
			acc += [("M9AS1", "REGADDSUB", "CECTRL", "RSTCTRL"), ("M9AS2", "REGPIPELINE", "CECTRL", "RSTCTRL")]
			if R("REGADDSUB") != R("REGPIPELINE"):
				err(f"accumulator {cn}: REGADDSUB {R('REGADDSUB')}, REGPIPELINE {R('REGPIPELINE')}: Yosys' model registers ADDSUB twice by REGADDSUB, nextpnr the second time by REGPIPELINE")
		else:
			for h, off in (("L", 0), ("H", 9)):
				for g in "AB":
					for i, x in enumerate(bus(P[g + h])):
						pair_in(cn, f"{g}.{off + i}", gpin(c, g, off + i), rn(x))
					reg(g + h, R(f"REGINPUT{g}"), f"CE{g}", f"RST{g}")
			pair_in(cn, "SIGNEDA", gpin(c, "SIGNED"), rn(P["SAH"]))
			pair_in(cn, "SIGNEDB", gpin(c, "SIGNED"), rn(P["SBH"]))
			pair_in(cn, "ADDSUB0", gpin(c, "ADDSUB"), rn(P["ADDSUB0"]))
			pair_in(cn, "ADDSUB1", gpin(c, "ADDSUB"), rn(P["ADDSUB1"]))
			pair_in(cn, "CIN", gpin(c, "CIN"), rn(P["CIN"]))
			acc += [("CIN1", "REGCIN", "CECIN", "RSTCIN"), ("CIN2", "REGPIPELINE", "CECIN", "RSTCIN")]
		for j in range(4 if wide else 2):
			reg(f"P{j}", R("REGPIPELINE"), "CEPIPE", "RSTPIPE")
		on = False
		for n, g, ce, rst in acc:
			compare_par(cn, "REG" + n, R(g), inst["par"]["REG" + n])
			if R(g) == "REGISTER":
				on = True
				gate = {"CEOUT": "CEO", "RSTOUT": "RSTO"}
				pair_in(cn, ce, gpin(c, ce), rn(P[gate.get(ce, ce)]))
				pair_in(cn, rst, gpin(c, rst), rn(P[gate.get(rst, rst)]))
		if on:
			compare_par(cn, "RESETACC", rm, inst["par"]["RESETACC"])
			pair_in(cn, "CLK", gpin(c, "CLK"), rn(P["CLK"]))

for cn, c in gold["cells"].items():
	if c["type"] in FFS and cn not in gold_seen_ff:
		err(f"flip-flop {cn}: nothing like it in the bitstream")
# a DCC whose enable is constant high passes the clock (the bitstream has no gate there): a buffer. One with a live enable must have its NX_DCC
for cn, c in gold["cells"].items():
	if c["type"] == "DCC" and cn not in matched_hard:
		if gpin(c, "CE") == "1":
			c.update(type="$pos", parameters=dict(A_SIGNED="0", A_WIDTH="1", Y_WIDTH="1"), port_directions=dict(A="input", Y="output"),
				connections=dict(A=c["connections"]["CLKI"], Y=c["connections"]["CLKO"]))
		else:
			err(f"clock gate {cn}: its enable is not constant high, and the bitstream has no gate for it")
unread = [cn for cn, c in gold["cells"].items() if (c["type"] in EBRS or c["type"] in LRAMS or c["type"] in GOLD_MULTS | {"DPR16X4", "PLL", "OSCA", "DCS"}) and cn not in matched_hard and cn not in remove_gold]
for cn in unread:
	err(f"hard cell {cn}: no partner in the bitstream")

# ---- gold: the cut, the names
for cn in remove_gold:
	del gold["cells"][cn]
for port in list(gold["ports"]):
	if port in ignored:
		del gold["ports"][port]
for name, b in extra_gold_in.items():
	gold["ports"][name] = dict(direction="input", bits=[b])
for name, b in extra_gold_out.items():
	gold["ports"][name] = dict(direction="output", bits=[b])
named = 0
seen = set()
for w, n in wire2net.items():
	if n in name2bit and n not in seen:
		seen.add(n)
		gold["netnames"]["n." + n] = dict(hide_name=0, bits=[name2bit[n]], attributes={})
		named += 1
json.dump(dict(creator="equiv_nexus", modules={top: gold}), open(os.path.join(out, "gold.json"), "w"))

# ---- gate
v = [f"module \\{top} ("]
ports = []
decl = []
assign_ports = []
for pname, pi in sorted(gold["ports"].items()):
	if pname.startswith(("bb.", "ctl.")):
		continue
	w = len(pi["bits"])
	d = pi["direction"]
	ports.append(f"\\{pname} ")
	decl.append(f"{d} {'[%d:0] ' % (w - 1) if w > 1 else ''}\\{pname} ;")
	for i in range(w):
		ref = f"\\{pname} [{i}]" if w > 1 else f"\\{pname} "
		pad = f"{pname}[{i}]" if w > 1 else pname
		if d == "input":
			if pad + "$O" in inputs:
				assign_ports.append(f"assign \\{pad}$O  = {ref};")
		else:
			if pad + "$I" in outputs:
				assign_ports.append(f"assign {ref} = \\{pad}$I ;")
			else:
				err(f"output {pad}: no pad in the bitstream")
for n in sorted(gate_in):
	ports.append(f"\\{n} ")
	decl.append(f"input \\{n} ;")
for n in sorted(gate_out):
	ports.append(f"\\{n} ")
	decl.append(f"output \\{n} ;")
v.append(", ".join(ports) + ");")
v += decl
names = set()
for l in gate_lines + assigns:
	names |= set(re.findall(r"\\(\S+)", l))
for n, t in gate_in.items():
	names |= set(re.findall(r"\\(\S+)", t))
for n, t in gate_out.items():
	names |= set(re.findall(r"\\(\S+)", t))
for x in inputs + outputs:
	names.add(x)
inst_names = {i["name"] for i in insts}
for n in sorted(names):
	if n not in gate_in and n not in gate_out and n not in inst_names:
		v.append(f"wire \\{n} ;")
v += assign_ports
for a in assigns:
	m = re.fullmatch(r"assign (.*?)\s*=\s*(.*);", a)
	v.append(f"assign {rn(m.group(1))} = {rn(m.group(2))};")
for n, t in gate_in.items():
	v.append(f"assign {t} = \\{n} ;")
for n, t in gate_out.items():
	v.append(f"assign \\{n}  = {t};")
v += gate_lines
v.append("endmodule")
open(os.path.join(out, "gate.v"), "w").write("\n".join(v) + "\n")

msg = f"{stat['ff']} flip-flops, {stat['ebr']} EBR, {stat['lram']} LRAM, {stat['mult']} multipliers, {stat['lutram']} LUT RAM bits, {stat['dcc']} clock gates, {stat.get('dcs', 0)} clock switches, {stat['pll']} PLLs, {stat['osc']} oscillators, {stat.get('tri', 0)} pads with an enable, {named} named nets"
if errors:
	print(f"STATIC FAIL {len(errors)} differences, first: {errors[0]}")
	for e in errors[:40]:
		print(e, file=sys.stderr)
else:
	print(f"STATIC ok {msg}")

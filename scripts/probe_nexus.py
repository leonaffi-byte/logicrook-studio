#!/usr/bin/env python3
# probe_nexus.py <work dir> <out.md> [prims|io|parts] [filter ...]   (WSL) what the open flow can do on Nexus, measured: one small design per feature, on one part of every die in the Oxide
# database, through Yosys synth_lattice, nextpnr-nexus and prjoxide pack; a matrix of the stage each one reached and the first error of the stage that stopped it.
# Three kinds: prims (every module of Yosys's cells_bb_nexus.v and the multiplier macros of cells_sim_nexus.v, instantiated with its inputs on a shift register and its outputs into a
# flip-flop; hand-written variants where the defaults cannot work), io (every IO standard the database lists or nextpnr names, in, out, tristate, on one pad of every bank), parts (every
# name in nextpnr's device list, with a trivial design). Each probe that packs also goes through the decompiler, which says whether the functional check models it or refuses it.
# A design passing here is not proven to work: the pack proves that the bits exist in the Oxide database, no more. No vendor tool, no fuzzing: open databases only.
# Env: NEXTPNR_NEXUS, PRJOXIDE, YOSYS_NEXUS, OXIDE_DB, JOBS (default 3).
import json, os, re, subprocess, sys
import resource
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
from concurrent.futures import ThreadPoolExecutor

NP = os.environ.get("NEXTPNR_NEXUS", "/opt/par/machxo-nexus/bin/nextpnr-nexus")
PACK = os.environ.get("PRJOXIDE", "/opt/par/machxo-nexus/bin/prjoxide")
Y = os.environ.get("YOSYS_NEXUS", "/opt/yosys-new/bin/yosys")
DB = os.environ.get("OXIDE_DB", "/root/par/machxo-nexus/prjoxide/database/LIFCL")
HERE = os.path.dirname(os.path.abspath(__file__))
VLOG = os.path.join(HERE, "..", "tools", "nexus_vlog.py")
LATTICE = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(Y))), "share", "yosys", "lattice")
JOBS = int(os.environ.get("JOBS", "3"))
# part per die, Yosys family, package name in the database, column
PARTS = [
	("LIFCL-40-9BG400C", "lifcl", "CABGA400", "LIFCL-40"),
	("LIFCL-17-9BG256C", "lifcl", "CABGA256", "LIFCL-17"),
	("LFD2NX-40-9BG256C", "lfd2nx", "CABGA256", "LFD2NX-40"),
]
HAND = {
	"osca": ("OSCA, 450 MHz divided", """wire c; (* keep *) OSCA #(.HF_CLK_DIV("8"), .HF_OSC_EN("ENABLED"), .LF_OUTPUT_EN("DISABLED")) u(.HFOUTEN(1'b1), .HFSDSCEN(1'b0), .HFCLKOUT(c), .LFCLKOUT(), .HFCLKCFG(), .HFSDCOUT());
		reg r = 0; always @(posedge c) r <= ~r; assign o[0] = r;"""),
	"pll": ("PLL, 25 MHz in, x4 on CLKOP", """wire c, l; (* keep *) PLL #(.ENCLK_CLKOP("ENABLED"), .DIVA("7"), .FBK_MMD_DIG("4"), .REF_MMD_DIG("1"))
		u(.REFCK(clk), .FBKCK(c), .ENCLKOP(1'b1), .PLLRESET(s[0]), .PLLPOWERDOWN_N(1'b1), .LEGACY(1'b0), .STDBY(1'b0), .CLKOP(c), .LOCK(l)); reg r = 0; always @(posedge c) r <= ~r; assign o[0] = r ^ l;"""),
	"dcc_gate": ("DCC with a live enable", """wire c; (* keep *) DCC u(.CLKI(clk), .CE(s[0]), .CLKO(c)); reg r = 0; always @(posedge c) r <= ~r; assign o[0] = r;"""),
	"dcs": ("DCS clock switch", """wire c; (* keep *) DCS u(.CLK0(clk), .CLK1(s[1]), .SEL(s[0]), .SELFORCE(1'b0), .DCSOUT(c)); reg r = 0; always @(posedge c) r <= ~r; assign o[0] = r;"""),
	"gsr": ("GSR", """(* keep *) GSR u(.GSR_N(s[0]), .CLK(clk)); reg r = 0; always @(posedge clk) r <= ~r; assign o[0] = r;"""),
	"lram_sp": ("SP512K, large RAM", """wire [31:0] q; (* keep *) SP512K #(.OUTREG("NO_REG"), .ECC_BYTE_SEL("BYTE_EN")) u(.DI(s[31:0]), .AD(s[45:32]), .CLK(clk), .CE(s[46]), .WE(s[47]), .CS(1'b1), .RSTOUT(1'b0), .CEOUT(1'b1), .BYTEEN_N(4'b0), .DO(q)); assign o = q;"""),
	"lram_infer": ("LRAM inferred, 32 x 16k (attribute lram)", """(* lram *) reg [31:0] m [0:16383]; reg [31:0] q; always @(posedge clk) begin if (s[0]) m[s[14:1]] <= s[46:15]; q <= m[s[14:1]]; end assign o = q;"""),
	"ebr_sp": ("SP16K", """wire [17:0] q; (* keep *) SP16K u(.DI(s[17:0]), .AD(s[31:18]), .CLK(clk), .CE(1'b1), .WE(s[32]), .CS(3'b0), .RST(1'b0), .DO(q)); assign o = q;"""),
	"ebr_dp": ("DP16K, both ports", """wire [17:0] a, b; (* keep *) DP16K u(.DIA(s[17:0]), .DIB(s[35:18]), .ADA(s[49:36]), .ADB(s[63:50]), .CLKA(clk), .CLKB(clk), .CEA(1'b1), .CEB(1'b1), .WEA(s[64]), .WEB(s[65]), .CSA(3'b0), .CSB(3'b0), .RSTA(1'b0), .RSTB(1'b0), .DOA(a), .DOB(b)); assign o = a ^ b;"""),
	"ebr_fifo": ("FIFO16K", """wire [35:0] q; (* keep *) FIFO16K u(.DIA(s[17:0]), .DIB(s[35:18]), .CKA(clk), .CKB(clk), .CEA(s[36]), .CEB(s[37]), .CSA(3'b0), .CSB(3'b0), .RSTA(1'b0), .RSTB(1'b0), .DOA(q[17:0]), .DOB(q[35:18])); assign o = q;"""),
	"ebr_outreg": ("EBR inferred with output register", """reg [8:0] m [0:511]; reg [8:0] q, q2; always @(posedge clk) begin if (s[0]) m[s[9:1]] <= s[18:10]; q <= m[s[27:19]]; q2 <= q; end assign o = q2;"""),
	"ebr_init": ("EBR inferred with contents", """reg [8:0] m [0:511]; integer i; initial for (i = 0; i < 512; i = i + 1) m[i] = i * 3; reg [8:0] q; always @(posedge clk) begin if (s[0]) m[s[9:1]] <= s[18:10]; q <= m[s[27:19]]; end assign o = q;"""),
	"lutram": ("LUT RAM inferred", """reg [3:0] m [0:15]; always @(posedge clk) if (s[0]) m[s[4:1]] <= s[8:5]; reg [3:0] q; always @(posedge clk) q <= m[s[12:9]]; assign o = q;"""),
	"mul9": ("multiplier inferred, 9 x 9", """reg [17:0] q; always @(posedge clk) q <= s[8:0] * s[17:9]; assign o = q;"""),
	"mul18": ("multiplier inferred, 18 x 18", """reg [35:0] q; always @(posedge clk) q <= s[17:0] * s[35:18]; assign o = q;"""),
	"mul36": ("multiplier inferred, 36 x 36", """reg [71:0] q; always @(posedge clk) q <= s[35:0] * s[71:36]; assign o = q;"""),
	"mac18": ("MAC inferred (lattice_dsp_nexus)", """reg [47:0] a = 0; always @(posedge clk) a <= a + s[17:0] * s[35:18]; assign o = a;"""),
	"ff_async": ("flip-flop, async set and reset", """reg a = 0, b = 1; always @(posedge clk, posedge s[0]) if (s[0]) a <= 0; else a <= s[1]; always @(posedge clk, posedge s[2]) if (s[2]) b <= 1; else b <= s[3]; assign o = {a, b};"""),
	"ff_neg": ("flip-flop, falling edge", """reg a = 0; always @(negedge clk) a <= s[1]; assign o[0] = a;"""),
	"latch": ("transparent latch", """reg a; always @* if (s[0]) a = s[1]; assign o[0] = a;"""),
	"iddrx1": ("IDDRX1 on a pad", """wire a, b; (* keep *) IDDRX1 u(.D(pad_i), .SCLK(clk), .RST(1'b0), .Q0(a), .Q1(b)); assign o = {a, b};"""),
	"oddrx1": ("ODDRX1 on a pad", """(* keep *) ODDRX1 u(.D0(s[0]), .D1(s[1]), .SCLK(clk), .RST(1'b0), .Q(pad_o)); assign o[0] = s[2];"""),
	"ifd": ("IFD1P3BX input register", """wire a; (* keep *) IFD1P3BX u(.D(pad_i), .SP(1'b1), .CK(clk), .PD(1'b0), .Q(a)); assign o[0] = a;"""),
	"ofd": ("OFD1P3BX output register", """(* keep *) OFD1P3BX u(.D(s[0]), .SP(1'b1), .CK(clk), .PD(1'b0), .Q(pad_o)); assign o[0] = s[2];"""),
	"delaya": ("DELAYA on a pad", """wire a; (* keep *) DELAYA u(.A(pad_i), .LOAD_N(1'b1), .MOVE(1'b0), .DIRECTION(1'b0), .Z(a)); assign o[0] = a;"""),
	"iddrx2": ("IDDRX2 with ECLKSYNC, ECLKDIV", """wire e, sc, a, b, c, d; (* keep *) ECLKSYNC es(.ECLKIN(clk), .STOP(1'b0), .ECLKOUT(e)); (* keep *) ECLKDIV #(.ECLK_DIV("2")) ed(.ECLKIN(e), .DIVRST(1'b0), .SLIP(1'b0), .DIVOUT(sc));
		(* keep *) IDDRX2 u(.D(pad_i), .ECLK(e), .SCLK(sc), .RST(1'b0), .ALIGNWD(1'b0), .Q0(a), .Q1(b), .Q2(c), .Q3(d)); assign o = {a, b, c, d};"""),
	"oddrx2": ("ODDRX2 with ECLKSYNC, ECLKDIV", """wire e, sc; (* keep *) ECLKSYNC es(.ECLKIN(clk), .STOP(1'b0), .ECLKOUT(e)); (* keep *) ECLKDIV #(.ECLK_DIV("2")) ed(.ECLKIN(e), .DIVRST(1'b0), .SLIP(1'b0), .DIVOUT(sc));
		(* keep *) ODDRX2 u(.D0(s[0]), .D1(s[1]), .D2(s[2]), .D3(s[3]), .ECLK(e), .SCLK(sc), .RST(1'b0), .Q(pad_o)); assign o[0] = s[4];"""),
	"dqs": ("DQSBUF, DDRDLL", """wire ck90, l, up; (* keep *) DDRDLL dl(.CLKIN(clk), .RST(1'b0), .UDDCNTL_N(1'b1), .FREEZE(1'b0), .LOCK(l)); (* keep *) DQSBUF db(.DQSI(pad_i), .ECLKIN(clk), .SCLK(clk), .RST(1'b0), .PAUSE(1'b0), .DQSW270(ck90), .DQSW(up)); assign o = {l, ck90, up};"""),
	"dphy": ("DPHY hard block, lanes on their pads by name", """(* keep, LOC = "DPHY0" *) DPHY u(.CLKREF(clk), .PDDPHY(1'b1), .PDPLL(1'b1)); assign o[0] = s[0];"""),
	"dphy_used": ("DPHY hard block, an output of it used by logic: the check must refuse, not float it", """wire l; (* keep, LOC = "DPHY0" *) DPHY u(.CLKREF(clk), .PDDPHY(1'b1), .PDPLL(1'b1), .LOCK(l)); assign o[0] = l ^ s[0];"""),
	"dphy_param": ("DPHY hard block, a parameter away from its default: the check must refuse", """(* keep, LOC = "DPHY0" *) DPHY #(.CN("0b11001"), .CM("0b11100101")) u(.CLKREF(clk), .PDDPHY(1'b1), .PDPLL(1'b1)); assign o[0] = s[0];"""),
	"seio33": ("SEIO33 by hand", """wire a; (* keep *) SEIO33 u(.PADDT(1'b1), .PADDO(1'b0), .PADDI(a), .IOPAD(pad_io)); assign o[0] = a;"""),
	"seio18": ("SEIO18 by hand", """wire a; (* keep *) SEIO18 u(.PADDT(1'b1), .PADDO(1'b0), .PADDI(a), .IOPAD(pad_io), .DOLP(1'b0), .INLP(), .INADC()); assign o[0] = a;"""),
	"tristate_ff": ("output with a tristate from logic", """assign pad_io = s[0] ? s[1] : 1'bz; assign o[0] = pad_io;"""),
}
# Primitives that are only soft cells in the flow: their _CORE form is not for use by hand
SKIP = {"LUT4", "LUT4_3", "INV"}


def sh(cmd, cwd, log, timeout=600):
	with open(os.path.join(cwd, log), "w") as f:
		try:
			return subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, timeout=timeout).returncode
		except subprocess.TimeoutExpired:
			f.write("\nERROR: timeout\n")
			return 124


def first_error(path):
	try:
		text = open(path, errors="replace").read()
	except OSError:
		return ""
	for l in text.split("\n"):
		if re.search(r"ERROR|panicked|Assertion|terminate called|error:", l):
			return re.sub(r"\s+", " ", l).strip()[:170]
	tail = [l for l in text.split("\n") if l.strip()]
	return (tail[-1][:170] if tail else "")


def parse_modules(path):
	"""module name -> [(direction, name, msb or None)]"""
	mods = {}
	text = re.sub(r"//.*", "", open(path).read())
	for m in re.finditer(r"\bmodule\s+(\w+)\b(.*?)\bendmodule\b", text, re.S):
		name, body = m.group(1), m.group(2)
		ports = []
		for d in re.finditer(r"\b(input|output|inout)\s+(?:wire\s+|reg\s+)?(?:\[(\d+):0\]\s*)?([\w\s,]+?)\s*[;)]", body):
			for p in d.group(3).split(","):
				p = p.strip()
				if re.fullmatch(r"\w+", p):
					ports.append((d.group(1), p, int(d.group(2)) if d.group(2) else None))
		mods[name] = ports
	return mods


def design_pins(part_row):
	"""(site, IO type) of pads known to work on this die, from the designs of the suite"""
	dn = {"LIFCL-40": "uart_lifcl", "LIFCL-17": "uart_lifcl17", "LFD2NX-40": "uart_lfd2nx"}[part_row[3]]
	t = open(os.path.join(HERE, "..", "designs", dn, "pins.pdc")).read()
	sites = re.findall(r"ldc_set_location -site \{(\w+)\} \[get_ports \{([^}]+)\}\]", t)
	types = {b: a for a, b in re.findall(r"IO_TYPE=(\w+)\} \[get_ports \{([^}]+)\}\]", t)}
	return [(s, types.get(p, "LVCMOS33")) for s, p in sites]


def pdc_for(pins, names):
	out = []
	for (site, std), n in zip(pins, names):
		out.append(f"ldc_set_location -site {{{site}}} [get_ports {{{n}}}]")
		out.append(f"ldc_set_port -iobuf {{IO_TYPE={std}}} [get_ports {{{n}}}]")
	return "\n".join(out) + "\n"


TEMPLATE = """module top(input clk, input din, input pad_i, output pad_o, inout pad_io, output reg qout);
	reg [127:0] s = 0;
	always @(posedge clk) s <= {{s[126:0], din}};
	wire [{omax}:0] o;
	{body}
	{pad_defaults}
	always @(posedge clk) qout <= ^o;
endmodule
"""


def body_of_prim(name, ports):
	con, k, oi = [], 0, 0
	for d, p, msb in ports:
		w = 1 if msb is None else msb + 1
		if d == "inout":
			con.append(f".{p}(pad_io)")
		elif d == "output":
			con.append(f".{p}(o[{oi + w - 1}:{oi}])" if w > 1 else f".{p}(o[{oi}])")
			oi += w
		elif re.match(r"^(CLK|CK|SCLK|ECLK|CLOCK)", p) and w == 1:
			con.append(f".{p}(clk)")
		else:
			if k + w > 128:
				k = 0
			con.append(f".{p}(s[{k + w - 1}:{k}])" if w > 1 else f".{p}(s[{k}])")
			k += w
	return f"(* keep *) {name} u({', '.join(con)});"


def fix_top(src, body):
	"""unused pad ports out of the way: a tristate port with no user would be a stray pad"""
	dflt = ""
	if not re.search(r"\bpad_io\b", body):
		dflt += "assign pad_io = 1'bz; "
	if not re.search(r"\bpad_o\b", body):
		dflt += "assign pad_o = 1'b0; "
	# o is as wide as what drives it: an undriven bit would make the parity x and remove all the logic
	if re.search(r"\bassign o = ", body):
		omax = 127
	else:
		idx = [int(a or b) for a, b in re.findall(r"\bo\[(?:(\d+):\d+|(\d+))\]", body)]
		omax = max(idx, default=0)
		if not idx:
			dflt += "assign o[0] = 1'b0; "
	return TEMPLATE.format(body=body, pad_defaults=dflt, omax=omax)


BANK18 = {"hand:iddrx2", "hand:oddrx2", "hand:delaya", "hand:dqs"}


def run_design(work, row, src, tag):
	part, fam, pkg, col = row
	os.makedirs(work, exist_ok=True)
	open(os.path.join(work, "t.v"), "w").write(src)
	pins = design_pins(row)
	if tag in BANK18:
		# these need a pad of a 1.8 V bank, with its fuller IOLOGIC
		iodb = json.load(open(os.path.join(DB, col, "iodb.json")))
		ip = iodb["packages"].index(pkg)
		p18 = [q["pins"][ip] for q in iodb["pads"] if q["bank"] in (3, 4, 5) and ip < len(q["pins"]) and q["pins"][ip] != "-" and not set(q.get("func", [])) & {"ADC_CN", "ADC_CP"} and not any(f.startswith(("VREF", "ADC", "COMP")) for f in q.get("func", []))]
		pins = list(pins)
		taken = {s for s, _ in pins}
		p18 = [s for s in p18 if s not in taken]
		pins[2] = (p18[0], "LVCMOS18H")
		pins[3] = (p18[1], "LVCMOS18H")
	open(os.path.join(work, "t.pdc"), "w").write(pdc_for(pins, ["clk", "din", "pad_i", "pad_o", "pad_io", "qout"]))
	rc = sh([Y, "-q", "-l", "y.log", "-p", f"read_verilog t.v; synth_lattice -family {fam} -top top -json t.json"], work, "y.out")
	if rc != 0:
		return dict(stage="yosys", msg=first_error(os.path.join(work, "y.log")) or first_error(os.path.join(work, "y.out")))
	rc = sh([NP, "--device", part, "--pdc", "t.pdc", "--json", "t.json", "--fasm", "t.fasm", "--seed", "1", "--freq", "20", "--timing-allow-fail", "--log", "n.log"], work, "n.out")
	if rc != 0:
		return dict(stage="nextpnr", msg=first_error(os.path.join(work, "n.log")) or first_error(os.path.join(work, "n.out")))
	rc = sh([PACK, "pack", "t.fasm", "t.bit"], work, "p.out")
	if rc != 0:
		return dict(stage="pack", msg=first_error(os.path.join(work, "p.out")))
	rc = sh(["python3", VLOG, "--db", DB, "--pdc", "t.pdc", "--package", pkg, "--prjoxide", PACK, "--work", "dec", "t.bit"], work, "d.out")
	feats = {re.sub(r"^[^.]+\.", "", l.strip()).split(".")[0] for l in open(os.path.join(work, "t.fasm")) if not l.startswith("#") and ".PIP." not in l and "." in l}
	feats = sorted(f for f in feats if not re.match(r"^(SLICE|PIO|BANK|DCC_)", f) and "MODE" not in f)[:6]
	r = dict(stage="ok", msg="", features=feats)
	if rc != 0:
		e = [l for l in open(os.path.join(work, "d.out"), errors="replace").read().split("\n") if l.strip()]
		r["check"] = "refused"
		r["why"] = e[-1][:150] if e else ""
	else:
		r["check"] = "modelled"
	# disk: only the logs are worth keeping, and only until the matrix is written
	for f in ("t.json", "t.fasm", "t.bit", "t.pdc", "y.log", "n.log"):
		try:
			os.remove(os.path.join(work, f))
		except OSError:
			pass
	subprocess.run(["rm", "-rf", os.path.join(work, "dec")])
	return r


def prims(work, flt):
	bb = parse_modules(os.path.join(LATTICE, "cells_bb_nexus.v"))
	sim = parse_modules(os.path.join(LATTICE, "cells_sim_nexus.v"))
	mods = {k: v for k, v in sim.items() if k.startswith(("MULT", "ACC", "OXIDE_")) is True and not k.startswith("OXIDE_")}
	mods.update(bb)
	jobs = []
	items = [(f"hand:{k}", v[0], fix_top("", v[1])) for k, v in HAND.items()]
	items += [(f"prim:{k}", "instantiated, default parameters", fix_top("", body_of_prim(k, v))) for k, v in sorted(mods.items()) if k not in SKIP]
	for name, what, src in items:
		if flt and not any(f in name for f in flt):
			continue
		for row in PARTS:
			jobs.append((name, what, row, src))
	res = {}
	def go(j):
		name, what, row, src = j
		w = os.path.join(work, "prim", row[3], name.replace(":", "_"))
		return (name, what, row[3], run_design(w, row, src, name))
	with ThreadPoolExecutor(JOBS) as ex:
		for name, what, col, r in ex.map(go, jobs):
			res.setdefault((name, what), {})[col] = r
	return res


IO33 = ["LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVCMOS10", "LVCMOS33D", "LVCMOS25D"]
IO18 = ["LVCMOS18H", "LVCMOS15H", "LVCMOS12H", "LVCMOS10H", "LVCMOS10R", "HSTL15_I", "HSUL12", "SSTL135_I", "SSTL135_II", "SSTL15_I", "SSTL15_II"]
DIFF = ["LVDS", "SLVS", "SUBLVDS", "SUBLVDSE", "LVDSE", "MIPI_DPHY", "HSUL12D", "HSTL15D_I", "SSTL135D_I", "SSTL135D_II", "SSTL15D_I", "SSTL15D_II", "MIPI_DPHY_LP"]
DIRS = {
	"in": "module top(input p, input a, input b, output y); assign y = p ^ a; endmodule\n",
	"out": "module top(input a, input b, output p, output y); assign p = a; assign y = b; endmodule\n",
	"tri": "module top(input a, input b, inout p, output y); assign p = a ? b : 1'bz; assign y = p; endmodule\n",
}


def io_probe(work, row, bank, pad, std, d, aux, jsons):
	part, fam, pkg, col = row
	w = os.path.join(work, "io", col, f"b{bank}_{std}_{d}")
	os.makedirs(w, exist_ok=True)
	t = [f"ldc_set_location -site {{{pad}}} [get_ports {{p}}]", f"ldc_set_port -iobuf {{IO_TYPE={std}}} [get_ports {{p}}]"]
	for s, n in zip(aux, ["a", "b", "y"]):
		t += [f"ldc_set_location -site {{{s}}} [get_ports {{{n}}}]", f"ldc_set_port -iobuf {{IO_TYPE=LVCMOS33}} [get_ports {{{n}}}]"]
	open(os.path.join(w, "t.pdc"), "w").write("\n".join(t) + "\n")
	rc = sh([NP, "--device", part, "--pdc", "t.pdc", "--json", jsons[(fam, d)], "--fasm", "t.fasm", "--seed", "1", "--freq", "20", "--timing-allow-fail", "--log", "n.log"], w, "n.out")
	if rc != 0:
		return (col, bank, std, d, "nextpnr", first_error(os.path.join(w, "n.log")) or first_error(os.path.join(w, "n.out")))
	rc = sh([PACK, "pack", "t.fasm", "t.bit"], w, "p.out")
	if rc != 0:
		return (col, bank, std, d, "pack", first_error(os.path.join(w, "p.out")))
	fasm = open(os.path.join(w, "t.fasm")).read()
	subprocess.run(["rm", "-rf", w])
	return (col, bank, std, d, "ok", "")


def io_pads(row):
	"""for each bank one pad of the package, and three pads in another 3.3 V bank for the helpers"""
	part, fam, pkg, col = row
	io = json.load(open(os.path.join(DB, col, "iodb.json")))
	ip = io["packages"].index(pkg)
	# banks 3 and 5 and most of the small parts have only pads with a second function: use those when no plain pad exists
	CONFIG = {"DONE", "INITN", "PROGRAMN", "MCLK", "SCLK", "MISO", "MOSI", "TDI", "TDO", "TCK", "TMS", "JTAGEN", "JTAG_EN", "CSN", "SCL", "SDA", "SI", "SO"}
	plain, second = {}, {}
	for pad in io["pads"]:
		if ip < len(pad["pins"]) and pad["pins"][ip] != "-" and pad["bank"] < 10 and not set(pad.get("func") or []) & CONFIG:
			(second if pad.get("func") else plain).setdefault(pad["bank"], []).append(pad)
	banks, any_pads = {}, {}
	for b in sorted(set(plain) | set(second)):
		order = plain.get(b, []) + second.get(b, [])
		first = [p for p in order if p.get("pio", 0) == 0] or order
		banks[b] = [p["pins"][ip] for p in first]
		any_pads[b] = [p["pins"][ip] for p in order]
	return banks, any_pads


def io(work, flt):
	out = []
	jsons = {}
	base = os.path.join(work, "io_syn")
	os.makedirs(base, exist_ok=True)
	for fam in sorted({r[1] for r in PARTS}):
		for d, src in DIRS.items():
			p = os.path.join(base, f"{fam}_{d}.v")
			open(p, "w").write(src)
			j = os.path.join(base, f"{fam}_{d}.json")
			if not os.path.exists(j):
				subprocess.run([Y, "-q", "-p", f"read_verilog {p}; synth_lattice -family {fam} -top top -json {j}"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
			jsons[(fam, d)] = j
	jobs = []
	for row in PARTS:
		if flt and row[3] not in flt:
			continue
		banks, anyp = io_pads(row)
		for bank, pads in sorted(banks.items()):
			others = [b for b in anyp if b != bank and b in (0, 1, 2, 6, 7) and len(anyp[b]) >= 3]
			aux = anyp[others[0]][:3] if others else []
			if len(aux) < 3:
				continue
			for std in IO33 + IO18 + DIFF:
				for d in DIRS:
					jobs.append((row, bank, pads[0], std, d, aux))
	res = {}
	with ThreadPoolExecutor(JOBS) as ex:
		for col, bank, std, d, stage, msg in ex.map(lambda j: io_probe(work, *j, jsons), jobs):
			res[(col, bank, std, d)] = (stage, msg)
	return res


def parts(work, flt=()):
	out = subprocess.run([NP, "--list-devices"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout.decode()
	names = [l.strip() for l in out.split("\n") if re.match(r"\s+L\w+", l)]
	if flt:
		names = [n for n in names if any(f in n for f in flt)]
	base = os.path.join(work, "parts")
	os.makedirs(base, exist_ok=True)
	src = "module top(input clk, output q); reg r = 0; always @(posedge clk) r <= ~r; assign q = r; endmodule\n"
	CONFIG_PADS = {"DONE", "INITN", "PROGRAMN", "MCLK", "SCLK", "MISO", "MOSI", "TDI", "TDO", "TCK", "TMS", "JTAGEN", "JTAG_EN", "CSN", "SCL", "SDA", "SI", "SO"}
	PKG = dict(BG400="CABGA400", MG289="CSBGA289", SG72="QFN72", MG121="CSFBGA121", BG256="CABGA256", UWG72="WLCSP72", BG196="CABGA196")
	open(os.path.join(base, "t.v"), "w").write(src)
	for fam in ("lifcl", "lfd2nx"):
		subprocess.run([Y, "-q", "-p", f"read_verilog t.v; synth_lattice -family {fam} -top top -json {fam}.json"], cwd=base, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
	def go(name):
		w = os.path.join(base, name)
		os.makedirs(w, exist_ok=True)
		fam = "lfd2nx" if name.startswith("LFD2NX") else "lifcl"
		die = re.match(r"(L\w+-\d+)", name).group(1)
		pk = PKG.get(re.match(r"L\w+-\d+-\d([A-Z]+\d+)", name).group(1))
		iodb = json.load(open(os.path.join(DB, die, "iodb.json")))
		if pk not in iodb["packages"]:
			subprocess.run(["rm", "-rf", w])
			return (name, f"package {pk} is not in the database of {die}")
		ip = iodb["packages"].index(pk)
		good = [q["pins"][ip] for q in iodb["pads"] if ip < len(q["pins"]) and q["pins"][ip] != "-" and q["bank"] in (0, 1, 2, 6, 7) and not set(q.get("func", [])) & CONFIG_PADS]
		if len(good) < 2:
			subprocess.run(["rm", "-rf", w])
			return (name, f"fewer than 2 plain pads in 3.3 V banks in {pk}")
		std = "IO_TYPE=LVCMOS33"
		open(os.path.join(w, "t.pdc"), "w").write(f"ldc_set_location -site {{{good[0]}}} [get_ports {{clk}}]\nldc_set_port -iobuf {{{std}}} [get_ports {{clk}}]\nldc_set_location -site {{{good[1]}}} [get_ports {{q}}]\nldc_set_port -iobuf {{{std}}} [get_ports {{q}}]\n")
		rc = sh([NP, "--device", name, "--pdc", "t.pdc", "--json", f"../{fam}.json", "--fasm", "t.fasm", "--seed", "1", "--freq", "20", "--timing-allow-fail", "--log", "n.log"], w, "n.out")
		msg = "" if rc == 0 else (first_error(os.path.join(w, "n.log")) or first_error(os.path.join(w, "n.out")))
		if rc == 0:
			rc2 = sh([PACK, "pack", "t.fasm", "t.bit"], w, "p.out")
			msg = "" if rc2 == 0 else "pack: " + first_error(os.path.join(w, "p.out"))
		subprocess.run(["rm", "-rf", w])
		return (name, msg)
	with ThreadPoolExecutor(JOBS) as ex:
		return list(ex.map(go, names))


def main():
	work, outp = sys.argv[1:3]
	kind = sys.argv[3] if len(sys.argv) > 3 else "prims"
	flt = sys.argv[4:]
	os.makedirs(work, exist_ok=True)
	o = []
	if kind == "prims":
		res = prims(work, flt)
		cols = [r[3] for r in PARTS]
		o.append("| probe | " + " | ".join(cols) + " | check | what |")
		o.append("|---|" + "---|" * len(cols) + "---|---|")
		errs = []
		for (name, what), row in res.items():
			cells = [row.get(c, {}).get("stage", "-") for c in cols]
			chk = sorted({row[c].get("check") for c in row if row[c].get("check")})
			o.append(f"| {name} | " + " | ".join(cells) + f" | {'/'.join(chk) or '-'} | {what} |")
			for c in cols:
				r = row.get(c, {})
				if r.get("stage") not in ("ok", None):
					errs.append(f"{name} {c} {r['stage']}: {r['msg']}")
				if r.get("why"):
					errs.append(f"{name} {c} refused: {r['why']}")
		o.append("")
		o.append("First errors:")
		o.append("```")
		o += errs
		o.append("```")
	elif kind == "io":
		res = io(work, flt)
		cols = sorted({r[3] for r in PARTS})
		rows = sorted({(k[2], k[3]) for k in res})
		banks = sorted({k[1] for k in res})
		for c in cols:
			have = [k for k in res if k[0] == c]
			if not have:
				continue
			o.append(f"### {c}")
			b = sorted({k[1] for k in have})
			o.append("| standard | dir | " + " | ".join(f"bank {x}" for x in b) + " |")
			o.append("|---|---|" + "---|" * len(b))
			for std, d in rows:
				o.append(f"| {std} | {d} | " + " | ".join(res.get((c, x, std, d), ("-", ""))[0] for x in b) + " |")
			o.append("")
		errs = sorted({re.sub(r"'[^']*'", "'...'", v[1]) for v in res.values() if v[1]})
		o.append("Errors seen (names replaced by '...'):")
		o.append("```")
		o += errs[:60]
		o.append("```")
	else:
		rs = parts(work, flt)
		ok = [n for n, m in rs if not m]
		o.append(f"{len(ok)} of {len(rs)} device names build a trivial design on two pads of that package.")
		for n, m in rs:
			if m:
				o.append(f"- {n}: {m}")
		dies = sorted({re.match(r"(L\w+-\d+)", n).group(1) for n, _ in rs})
		o.append(f"Dies in the list: {', '.join(dies)}")
	open(outp, "w").write("\n".join(o) + "\n")
	print(f"written {outp}")


if __name__ == "__main__":
	main()

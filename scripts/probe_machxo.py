#!/usr/bin/env python3
# probe_machxo.py <work dir> <out.md> [probe or part filter ...]   (WSL) what the open flow can do on MachXO2 / XO3 / XO3D,
# measured: one small design per feature, on one part of every die, through Yosys synth_lattice, nextpnr-machxo2 and
# ecppack; a matrix of the stage each one reached and the first error of the stage that stopped it. Primitives Yosys has no
# cell for get a blackbox stub, so that nextpnr's answer is seen too. A design passing here is not proven to work:
# ecppack only proves the bits exist in the Trellis database, see check_machxo.sh for what is checked functionally.
# Env: NEXTPNR_XO, ECPPACK, YOSYS_LATTICE, JOBS (default 6). Fuzzing: none; existing open databases only.
import json, os, re, shutil, subprocess, sys
import resource
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))	# ecppack aborts on settings it cannot set: no crash dumps
from concurrent.futures import ThreadPoolExecutor

NP = os.environ.get("NEXTPNR_XO", "/opt/par/machxo-nexus/bin/nextpnr-machxo2")
PACK = os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack")
Y = os.environ.get("YOSYS_LATTICE", "/opt/yosys-new/bin/yosys")
DB = "/opt/lattice-oss/share/trellis/database"
HERE = os.path.dirname(os.path.abspath(__file__))
# part (one per die), Yosys family, package, Trellis family / die
PARTS = [
	("LCMXO2-256HC-6TG100C", "xo2", "TQFP100", "MachXO2/LCMXO2-256"),
	("LCMXO2-640HC-6TG100C", "xo2", "TQFP100", "MachXO2/LCMXO2-640"),
	("LCMXO2-1200HC-6TG100C", "xo2", "TQFP100", "MachXO2/LCMXO2-1200"),
	("LCMXO2-2000HC-6TG100C", "xo2", "TQFP100", "MachXO2/LCMXO2-2000"),
	("LCMXO2-4000HC-6TG144C", "xo2", "TQFP144", "MachXO2/LCMXO2-4000"),
	("LCMXO2-7000HC-6TG144C", "xo2", "TQFP144", "MachXO2/LCMXO2-7000"),
	("LCMXO3LF-1300E-6MG121C", "xo3", "CSFBGA121", "MachXO3/LCMXO3-1300"),
	("LCMXO3LF-2100E-6MG121C", "xo3", "CSFBGA121", "MachXO3/LCMXO3-2100"),
	("LCMXO3LF-4300C-6BG256C", "xo3", "CABGA256", "MachXO3/LCMXO3-4300"),
	("LCMXO3LF-6900C-6BG256C", "xo3", "CABGA256", "MachXO3/LCMXO3-6900"),
	("LCMXO3LF-9400C-6BG256C", "xo3", "CABGA256", "MachXO3/LCMXO3-9400"),
	("LCMXO3D-4300HC-6BG256C", "xo3d", "CABGA256", "MachXO3D/LCMXO3D-4300"),
	("LCMXO3D-9400HC-6BG256C", "xo3d", "CABGA256", "MachXO3D/LCMXO3D-9400"),
]
PORTS = "input clk, input [3:0] a, output [3:0] y"
CTR = "reg [7:0] c = 0; always @(posedge clk) c <= c + 1; "


def bb(name, ports, params=""):	# stub for a primitive Yosys does not know
	return f"(* blackbox *) module {name} {params}({ports}); endmodule\n"


def wrap(body, extra=""):
	return extra + f"module top({PORTS});\n{body}\nendmodule\n"


def bram(width, depth, abits):
	return wrap(f"""	reg [{width - 1}:0] m [0:{depth - 1}]; reg [{width - 1}:0] q; reg [{abits - 1}:0] wa = 0, ra = 0;
	initial m[1] = 1;
	always @(posedge clk) begin wa <= wa + a[0]; ra <= ra + a[1]; if (a[2]) m[wa] <= {{{width}{{a[3]}}}}; q <= m[ra]; end
	assign y = q;""")


def ebr_inst(cell, conn, params=""):
	return wrap(f"	{cell} {params} u ({conn});\n	assign y[3:1] = 0;")


FAB = "(.DI0(a[0]), .DI1(a[1]), .AD0(a[2]), .AD1(a[3]), .AD2(a[0]), .AD3(a[1]), .CLK(clk), .CE(1'b1), .OCE(1'b1), .WE(a[2]), .RST(1'b0), .CS0(1'b0), .CS1(1'b0), .CS2(1'b0), .DO0(y[0]))"
# name -> (Verilog, parts it applies to (substring of the part name, "" all), what it is)
PROBES = {
	"lut_ff_carry": (wrap(CTR + "assign y = c[7:4] ^ a;"), "LUT4, TRELLIS_FF, CCU2D"),
	"widelut": (wrap("reg [63:0] t = 64'h0123456789abcdef; reg [5:0] s; always @(posedge clk) s <= {s[1:0], a}; assign y = {3'b0, t[s]};"), "LUT6 from PFUMX, L6MUX21 (attribute: synth -widelut)"),
	"ff_set_async": (wrap("reg [3:0] q; always @(posedge clk or posedge a[0]) if (a[0]) q <= 4'hf; else if (a[1]) q <= a; assign y = q;"), "async set, clock enable"),
	"ff_neg_sync": (wrap("reg [3:0] q; always @(negedge clk) if (a[0]) q <= 0; else q <= a; assign y = q;"), "falling edge, sync reset"),
	"latch": (wrap("reg [3:0] q; always @* if (a[0]) q = a; assign y = q;"), "transparent latch"),
	"lutram": (bram(4, 16, 4), "distributed RAM inferred (16x4)"),
	"bram_x9": (bram(9, 1024, 10), "EBR inferred, DP8KC x9"),
	"bram_x18": (bram(18, 512, 9), "EBR inferred, PDPW8KC x18"),
	"bram_x4": (bram(4, 2048, 11), "EBR inferred x4"),
	"bram_x2": (bram(2, 4096, 12), "EBR inferred x2"),
	"bram_x1": (bram(1, 8192, 13), "EBR inferred x1"),
	"SP8KC": (ebr_inst("SP8KC", ".DI0(a[0]), .AD3(a[1]), .CLK(clk), .CE(1'b1), .OCE(1'b1), .WE(a[2]), .RST(1'b0), .CS0(1'b0), .CS1(1'b0), .CS2(1'b0), .DO0(y[0])"), "primitive"),
	"FIFO8KB": (ebr_inst("FIFO8KB", ".DI0(a[0]), .CSW0(1'b0), .CSW1(1'b0), .CSR0(1'b0), .CSR1(1'b0), .WE(a[1]), .RE(a[2]), .ORE(1'b1), .CLKW(clk), .CLKR(clk), .RST(1'b0), .RPRST(1'b0), .DO0(y[0])"), "hard FIFO"),
	"EHXPLLJ": (wrap('wire o; EHXPLLJ #(.CLKI_DIV(1), .CLKFB_DIV(4), .CLKOP_DIV(8), .CLKOP_CPHASE(7), .FEEDBK_PATH("CLKOP")) u (.CLKI(clk), .CLKFB(o), .CLKOP(o), .RST(1\'b0), .STDBY(1\'b0)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;'), "PLL"),
	"OSC": (wrap('wire o; OSCNAME #(.NOM_FREQ("24.18")) u (.STDBY(1\'b0), .OSC(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;'), "internal oscillator (OSCH; XO3D OSCJ)"),
	"GSR": (wrap("GSR u (.GSR(a[0])); " + CTR + "assign y = c[3:0];"), "global set/reset"),
	"SGSR": (wrap("SGSR u (.GSR(a[0]), .CLK(clk)); " + CTR + "assign y = c[3:0];"), "synchronous GSR"),
	"START": (wrap("START u (.STARTCLK(clk)); " + CTR + "assign y = c[3:0];"), "startup clock"),
	"TSALL": (wrap("TSALL u (.TSALL(a[0])); " + CTR + "assign y = c[3:0];"), "tristate all"),
	"DCCA": (wrap("wire o; DCCA u (.CLKI(clk), .CE(a[0]), .CLKO(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;"), "clock enable buffer"),
	"DCMA": (wrap("wire o; DCMA u (.CLK0(clk), .CLK1(a[0]), .SEL(a[1]), .DCMOUT(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;"), "clock mux"),
	"ECLKSYNCA": (wrap("wire o; ECLKSYNCA u (.ECLKI(clk), .STOP(1'b0), .ECLKO(o)); CLKDIVC d (.RST(1'b0), .CLKI(o), .ALIGNWD(1'b0), .CDIV1(y[0])); assign y[3:1] = 0;"), "edge clock sync + divider"),
	"ECLKBRIDGECS": (wrap("wire o; ECLKBRIDGECS u (.CLK0(clk), .CLK1(a[0]), .SEL(a[1]), .ECSOUT(o)); CLKDIVC d (.RST(1'b0), .CLKI(o), .ALIGNWD(1'b0), .CDIV1(y[0])); assign y[3:1] = 0;"), "edge clock bridge"),
	"CLKDIVC": (wrap('wire o; CLKDIVC #(.DIV("2.0")) u (.RST(1\'b0), .CLKI(clk), .ALIGNWD(1\'b0), .CDIV1(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;'), "clock divider"),
	"EFB": (wrap("EFB u (.WBCLKI(clk), .WBRSTI(1'b0), .WBCYCI(a[0]), .WBSTBI(a[0]), .WBWEI(a[1]), .WBADRI0(a[2]), .WBDATI0(a[3]), .WBDATO0(y[0])); assign y[3:1] = 0;",
		bb("EFB", "input WBCLKI, WBRSTI, WBCYCI, WBSTBI, WBWEI, WBADRI0, WBDATI0, output WBDATO0")), "hard I2C, SPI, timer, UFM (user flash) on Wishbone"),
	"PCNTR": (wrap("PCNTR u (.CLK(clk), .USERTIMEOUT(a[0]), .USERSTDBY(a[1]), .STDBY(y[0])); assign y[3:1] = 0;", bb("PCNTR", "input CLK, USERTIMEOUT, USERSTDBY, output STDBY")), "power controller"),
	"SEDFA": (wrap("SEDFA u (.SEDENABLE(a[0]), .SEDSTART(a[1]), .SEDFRCERR(a[2]), .SEDSTDBY(a[3]), .SEDDONE(y[0])); assign y[3:1] = 0;", bb("SEDFA", "input SEDENABLE, SEDSTART, SEDFRCERR, SEDSTDBY, output SEDDONE")), "soft error detect"),
	"JTAGF": (wrap("JTAGF u (.TDI(a[0]), .TMS(a[1]), .TCK(a[2]), .JTDO1(a[3]), .JTDO2(1'b0), .JTDI(y[0]), .JTCK(y[1]), .JSHIFT(y[2]), .JUPDATE(y[3]));", bb("JTAGF", "input TDI, TMS, TCK, JTDO1, JTDO2, output JTDI, JTCK, JSHIFT, JUPDATE")), "user JTAG access"),
	"IFS1P3DX": (wrap("wire i; IB b (.I(a[0]), .O(i)); (* syn_useioff, ioff_dir=\"input\" *) IFS1P3DX r (.D(i), .SP(1'b1), .SCLK(clk), .CD(1'b0), .Q(y[0])); assign y[3:1] = 0;"), "input register in the IO cell"),
	"OFS1P3DX": (wrap("wire o; OFS1P3DX r (.D(a[0]), .SP(1'b1), .SCLK(clk), .CD(1'b0), .Q(o)); OB b (.I(o), .O(y[0])); assign y[3:1] = 0;"), "output register in the IO cell"),
	"IDDRXE": (wrap("wire i; IB b (.I(a[0]), .O(i)); IDDRXE r (.D(i), .SCLK(clk), .RST(1'b0), .Q0(y[0]), .Q1(y[1])); assign y[3:2] = 0;", bb("IDDRXE", "input D, SCLK, RST, output Q0, Q1")), "DDR input"),
	"ODDRXE": (wrap("wire o; ODDRXE r (.D0(a[0]), .D1(a[1]), .SCLK(clk), .RST(1'b0), .Q(o)); OB b (.I(o), .O(y[0])); assign y[3:1] = 0;", bb("ODDRXE", "input D0, D1, SCLK, RST, output Q")), "DDR output"),
	"IDDRX2E": (wrap("wire i; IB b (.I(a[0]), .O(i)); IDDRX2E r (.D(i), .ECLK(clk), .SCLK(clk), .RST(1'b0), .ALIGNWD(1'b0), .Q0(y[0]), .Q1(y[1]), .Q2(y[2]), .Q3(y[3]));", bb("IDDRX2E", "input D, ECLK, SCLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3")), "gearing x2"),
	"DELAYE": (wrap("wire i, d; IB b (.I(a[0]), .O(i)); DELAYE r (.A(i), .Z(y[0])); assign y[3:1] = 0;", bb("DELAYE", "input A, output Z")), "input delay"),
	"DQSDLLC": (wrap("DQSDLLC r (.CLK(clk), .RST(1'b0), .UDDCNTLN(1'b1), .FREEZE(1'b0), .LOCK(y[0])); assign y[3:1] = 0;", bb("DQSDLLC", "input CLK, RST, UDDCNTLN, FREEZE, output LOCK")), "DQS DLL"),
	"tristate": (wrap("wire i; BB b (.I(a[0]), .T(a[1]), .O(i), .B(y[0])); assign y[3:1] = {3{i}};"), "tristate pad (BB) with feedback"),
}
# IO standards: top(input a, output y), the pad under test tried on one pad of each chip side (standards exist only on some
# sides); attributes on a side where the base standard works. A result counts only if the setting reaches the configuration.
IO_STD = ["LVTTL33", "LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVCMOS25R33", "LVCMOS18R33", "LVCMOS15R33", "LVCMOS12R33", "LVCMOS10R33", "LVCMOS10R25",
	"PCI33", "SSTL25_I", "SSTL25_II", "SSTL18_I", "SSTL18_II", "HSTL18_I", "HSTL18_II", "LVDS25", "LVDS25E", "BLVDS25", "BLVDS25E", "MLVDS25", "MLVDS25E", "LVPECL33", "LVPECL33E", "RSDS25", "RSDS25E",
	"MIPI", "SSTL25D_I", "SSTL25D_II", "SSTL18D_I", "SSTL18D_II", "HSTL18D_I", "HSTL18D_II", "LVTTL33D", "LVCMOS33D", "LVCMOS25D", "LVCMOS18D", "LVCMOS15D", "LVCMOS12D"]
IO_ATTR = [("PULLMODE=UP", "in"), ("PULLMODE=DOWN", "in"), ("PULLMODE=NONE", "in"), ("PULLMODE=KEEPER", "in"), ("SLEWRATE=FAST", "out"), ("SLEWRATE=SLOW", "out"),
	("DRIVE=4", "out"), ("DRIVE=8", "out"), ("DRIVE=12", "out"), ("DRIVE=16", "out"), ("DRIVE=24", "out"), ("OPENDRAIN=ON", "out"), ("HYSTERESIS=SMALL", "in"), ("HYSTERESIS=LARGE", "in"),
	("CLAMP=ON", "in"), ("CLAMP=OFF", "in"), ("IO_TYPE=LVDS25 DIFFRESISTOR=100", "in")]
IO_DIES = ("LCMXO2-2000", "LCMXO2-1200", "LCMXO2-7000", "LCMXO3LF-4300", "LCMXO3LF-9400", "LCMXO3D-9400")
IO_TOP = "module top(input a, output y);\n\tassign y = a;\nendmodule\n"


# proof in the configuration that the block was really used; "ok*" if it is missing (for example an IO register left in the fabric)
EVIDENCE = {"lutram": r"MODE DPRAM", "bram_x9": r"EBR\.MODE", "bram_x18": r"PDPW8KC", "bram_x4": r"DATA_WIDTH_\w+ 4\b", "bram_x2": r"DATA_WIDTH_\w+ 2\b",
	"bram_x1": r"DATA_WIDTH_\w+ 1\b", "EHXPLLJ": r"FEEDBK_PATH", "OSC": r"OSC[HJ]\.MODE", "GSR": r"GSR\.GSRMODE", "SGSR": r"GSR\.SYNCMODE SYNC", "DCCA": r"DCC\d?\.|arc: \S*CE\S*DCC",
	"IFS1P3DX": r"IOLOGIC[A-D]?\.", "OFS1P3DX": r"IOLOGIC[A-D]?\.", "lut_ff_carry": r"MODE CCU2", "widelut": r"arc: \S*M\d "}


def sh(cmd, cwd, log):
	with open(log, "w") as f:
		return subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode


def first_error(log):
	try:
		text = open(log, errors="replace").read()
	except OSError:
		return "(no log)"
	for pat in (r"what\(\):\s*(.*)", r"(ERROR.*)", r"(cannot set \S+)", r"(.*(?:[Ee]rror|not found|unsupported).*)"):
		m = re.search(pat, text)
		if m:
			return re.sub(r"\s+", " ", m.group(1).strip())[:170]
	return "(no message)"


def lpf(names, iodb, package, extra=""):
	"""pads for the port bits: clock on a clock pad, others in name order"""
	r = subprocess.run([sys.executable, os.path.join(HERE, "machxo_pins.py"), names, "top", iodb, package, "clk"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
	if r.returncode:
		raise RuntimeError(r.stderr.strip())
	return r.stdout + extra


def run(work, part, src, tag, widelut=False):
	dev, yf, pkg, die = part
	W = os.path.join(work, dev, tag)
	shutil.rmtree(W, ignore_errors=True)
	os.makedirs(W)
	with open(os.path.join(W, "t.v"), "w") as f:
		f.write(src.replace("OSCNAME", "OSCJ" if yf == "xo3d" else "OSCH"))
	syn = f"read_verilog t.v; synth_lattice -family {yf} {'-widelut' if widelut else ''} -top top -json t.json"
	if sh([Y, "-q", "-p", syn], W, W + "/yosys.log"):
		return "yosys", first_error(W + "/yosys.log")
	sh([Y, "-q", "-p", "read_verilog t.v; hierarchy -top top; proc; write_json p.json"], W, W + "/ports.log")
	try:
		text = lpf(W + "/p.json", f"{DB}/{die}/iodb.json", pkg)
	except RuntimeError as e:
		return "pins", str(e)[:170]
	open(W + "/t.lpf", "w").write(text)
	if sh([NP, "--device", dev, "--lpf", "t.lpf", "--json", "t.json", "--textcfg", "t.config", "--seed", "1", "--freq", "12", "--timing-allow-fail"], W, W + "/nextpnr.log"):
		return "nextpnr", first_error(W + "/nextpnr.log")
	if sh([PACK, "t.config", "t.bit"], W, W + "/ecppack.log"):
		return "ecppack", first_error(W + "/ecppack.log")
	if tag in EVIDENCE and not re.search(EVIDENCE[tag], open(W + "/t.config").read()):
		return "ok*", f"builds, but {EVIDENCE[tag]} is not in the configuration"
	return "ok", ""


def side_pads(part):
	"""one pad per chip side for the pad under test: {side: pin}"""
	dev, yf, pkg, die = part
	db = json.load(open(f"{DB}/{die}/iodb.json"))
	pins = db["packages"][pkg]
	func = {(m["row"], m["col"], m["pio"]): m.get("function", "") for m in db["pio_metadata"]}
	mr, mc = max(m["row"] for m in db["pio_metadata"]), max(m["col"] for m in db["pio_metadata"])
	sides = {}
	for pin, p in sorted(pins.items()):
		if re.search(r"TMS|TCK|TDI|TDO|JTAGENB|PROGRAMN|INITN|DONE|CCLK|MCLK|SN|SI/|SO/|CSSPI|SCL|SDA|TSALL", func.get((p["row"], p["col"], p["pio"]), "")) or p["pio"] != "A":
			continue
		sd = "T" if p["row"] == 0 else "B" if p["row"] == mr else "L" if p["col"] == 0 else "R" if p["col"] == mc else None
		if sd:
			sides.setdefault(sd, pin)
	return sides


def run_io(work, part, label, setting, direction):
	"""the sides of the chip where this IO setting packs: "T B L R" (input or output), and the errors of the others"""
	dev, yf, pkg, die = part
	W0 = os.path.join(work, dev, "io_" + re.sub(r"\W", "_", label) + "_" + direction)
	shutil.rmtree(W0, ignore_errors=True)
	os.makedirs(W0)
	open(W0 + "/t.v", "w").write(IO_TOP)
	sh([Y, "-q", "-p", f"read_verilog t.v; synth_lattice -family {yf} -top top -json t.json"], W0, W0 + "/yosys.log")
	pads = side_pads(part)
	ok, err = [], {}
	for sd, pin in sorted(pads.items()):
		far = next(p for s2, p in sorted(pads.items()) if p != pin)
		und, oth = ("a", "y") if direction == "in" else ("y", "a")
		lp = f'LOCATE COMP "{und}" SITE "{pin}";\nIOBUF PORT "{und}" {setting};\nLOCATE COMP "{oth}" SITE "{far}";\nIOBUF PORT "{oth}" IO_TYPE=LVCMOS33;\n'
		W = W0 + "/" + sd
		os.makedirs(W)
		open(W + "/t.lpf", "w").write(lp)
		if sh([NP, "--device", dev, "--lpf", "t.lpf", "--json", "../t.json", "--textcfg", "t.config", "--seed", "1", "--freq", "12", "--timing-allow-fail"], W, W + "/nextpnr.log"):
			err["nextpnr"] = first_error(W + "/nextpnr.log"); continue
		if sh([PACK, "t.config", "t.bit"], W, W + "/ecppack.log"):
			err["ecppack"] = first_error(W + "/ecppack.log"); continue
		cfg = open(W + "/t.config").read()
		k, v = setting.split()[-1].split("=")
		hit = re.search(rf"BASE_TYPE \w*_{v}\b", cfg) if k == "IO_TYPE" else re.search(rf"PIO[A-D]\.{k} {v}\b", cfg)
		if hit:
			ok.append(sd)
		else:
			err["ignored"] = "nextpnr accepted it, the configuration does not have it"
	return " ".join(ok), err


def main():
	work, out = sys.argv[1:3]
	flt = sys.argv[3:]
	jobs, io_jobs = [], []
	for part in PARTS:
		if flt and not any(x in part[0] for x in flt):
			continue
		for name, (src, _) in PROBES.items():
			jobs.append((part, name, src, name, name == "widelut"))
		if any(x in part[0] for x in IO_DIES):
			for std in IO_STD:
				for d in ("in", "out"):
					io_jobs.append((part, std, "IO_TYPE=" + std, d))
			for attr, d in IO_ATTR:
				io_jobs.append((part, attr, attr, d))
	res, ios = {}, {}
	def go(j):
		part, name, src, tag, wl = j
		try:
			res[(part[0], name)] = run(work, part, src, tag, wl)
		except Exception as e:
			res[(part[0], name)] = ("script", str(e)[:170])
	def goio(j):
		part, label, setting, d = j
		try:
			ios[(part[0], label, d)] = run_io(work, part, label, setting, d)
		except Exception as e:
			ios[(part[0], label, d)] = ("", {"script": str(e)[:170]})
	with ThreadPoolExecutor(int(os.environ.get("JOBS", "6"))) as ex:
		list(ex.map(go, jobs))
		list(ex.map(goio, io_jobs))
	parts = [p[0] for p in PARTS if any(k[0] == p[0] for k in res)]
	names = list(PROBES)
	short = lambda p: p.split("-", 1)[1].split("-")[0] if p.startswith("LCMXO2") else p.replace("LCMXO3LF-", "3-").replace("LCMXO3D-", "3D-").rsplit("-", 1)[0]
	with open(out, "w") as f:
		f.write("| probe | " + " | ".join(short(p) for p in parts) + " | what |\n|---|" + "---|" * (len(parts) + 1) + "\n")
		msgs = {}
		for n in names:
			row = []
			for p in parts:
				st, msg = res.get((p, n), ("-", ""))
				row.append(st)
				if msg:
					msgs.setdefault((n, st, re.sub(r"'[^']*'|\d+", "#", msg)), (msg, []))[1].append(short(p))
			f.write(f"| {n} | " + " | ".join(row) + " | " + PROBES[n][1] + " |\n")
		f.write("\nFirst error per probe:\n\n")
		for (n, st, _), (msg, ps) in msgs.items():
			f.write(f"- {n} [{st}, {' '.join(ps)}]: {msg}\n")
		ip = [p[0] for p in PARTS if any(k[0] == p[0] for k in ios)]
		if ip:
			f.write("\nIO standards and attributes: chip sides (T B L R) where it reaches the configuration and packs, input / output; - nowhere.\n\n")
			f.write("| setting | " + " | ".join(short(p) for p in ip) + " |\n|---|" + "---|" * len(ip) + "\n")
			em = {}
			for label in list(IO_STD) + [a for a, _ in IO_ATTR]:
				row = []
				for p in ip:
					c = []
					for d in ("in", "out"):
						if (p, label, d) in ios:
							o, err = ios[(p, label, d)]
							c.append(o.replace(" ", "") or "-")
							for st, msg in err.items():
								em.setdefault((label, d, st, re.sub(r"\d+|[A-Z]\w+_\w+", "#", msg)), msg)
					row.append(" / ".join(c))
				f.write(f"| {label} | " + " | ".join(row) + " |\n")
			f.write("\nWhy not (one per setting):\n\n")
			for (label, d, st, _), msg in em.items():
				f.write(f"- {label} {d} [{st}]: {msg}\n")


main()

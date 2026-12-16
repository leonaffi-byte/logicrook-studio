#!/usr/bin/env python3
# gen_machxo_cells.py   (WSL) writes the small test designs designs/xp_<cell>_<xo2|xo3|xo3d>: one per cell the check models (oscillator, PLL, global reset, tristate, IO
# registers, DDR, latch, clock mux), on one part of each family, pins picked from Trellis' IO database. scripts/mutate_machxo.py plants faults into their builds.
import json, os, re

DB = "/opt/lattice-oss/share/trellis/database"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PARTS = {
	"xo2": ("LCMXO2-1200HC-6TG144C", "TQFP144", "MachXO2/LCMXO2-1200"),
	"xo3": ("LCMXO3LF-1300E-6MG121C", "CSFBGA121", "MachXO3/LCMXO3-1300"),
	"xo3d": ("LCMXO3D-4300HC-6BG256C", "CABGA256", "MachXO3D/LCMXO3D-4300"),
}
PLL_PARTS = {"xo3": ("LCMXO3LF-2100E-6MG121C", "CSFBGA121", "MachXO3/LCMXO3-2100")}	# a part with a PLL in that package
CNT = "reg [7:0] r = 0; always @(posedge c) if (rst) r <= 0; else if (en) r <= r + 1;\n"
DESIGNS = {
	"osc": dict(ports="input rst, input en, output [7:0] q", freq=26, body=
		'wire c; OSCH #(.NOM_FREQ("26.60")) o (.STDBY(1\'b0), .OSC(c));\n' + CNT + "assign q = r;"),
	"pll": dict(ports="input clk, input rst, input en, output lock, output [7:0] q, output [3:0] s", freq=100, body=
		'wire c, c2, fb; EHXPLLJ #(.CLKI_DIV(1), .CLKFB_DIV(2), .CLKOP_DIV(8), .CLKOS_DIV(16), .CLKOP_CPHASE(7), .CLKOS_CPHASE(15), .CLKOS2_ENABLE("DISABLED"), .CLKOS3_ENABLE("DISABLED"),\n'
		'\t.FEEDBK_PATH("CLKOP")) p (.CLKI(clk), .CLKFB(fb), .CLKOP(fb), .CLKOS(c2), .LOCK(lock), .RST(1\'b0), .STDBY(1\'b0));\n'
		'assign c = fb;\n' + CNT + "reg [3:0] t = 0; always @(posedge c2) t <= t + 1;\nassign q = r, s = t;"),
	"gsr": dict(ports="input clk, input rstn, input [3:0] d, output [7:0] q", freq=25, body=
		"GSR g (.GSR(rstn));\nreg [7:0] r = 0; always @(posedge clk or negedge rstn) if (!rstn) r <= 0; else r <= r + d;\nassign q = r;"),
	"tri": dict(ports="input clk, input rst, input oe, input [3:0] d, inout [3:0] io, output [3:0] z, output [3:0] s", freq=25, body=
		"reg [3:0] r = 0, a = 0; always @(posedge clk) if (rst) begin r <= 0; a <= 0; end else begin r <= r + d; a <= io; end\n"
		"assign io = oe ? r : 4'bz;\nassign z[1:0] = d[0] ? r[1:0] : 2'bz;\nassign z[3:2] = r[3:2];\nassign s = a;"),
	"ioreg": dict(ports="input clk, input rst, input ce, input p, output [1:0] y, input [1:0] d, output po, output pt, output [3:0] c", freq=25, opts="--xo2-ioff", body=
		'wire i, o, t;\nIFS1P3DX #(.GSR("DISABLED")) ri (.D(p), .SP(ce), .SCLK(clk), .CD(rst), .Q(i));\n'
		'OFS1P3DX #(.GSR("DISABLED")) ro (.D(d[0]), .SP(ce), .SCLK(clk), .CD(rst), .Q(o));\n'
		'OFS1P3DX #(.GSR("DISABLED")) rt (.D(d[1]), .SP(ce), .SCLK(clk), .CD(rst), .Q(t));\n'
		"OB bo (.I(o), .O(po));\nOBZ bt (.I(d[0]), .T(t), .O(pt));\nreg h = 0; always @(posedge clk) h <= i;\nassign y = {h, i};\nreg [3:0] n = 0; always @(posedge clk) n <= n + d;\nassign c = n;"),
	"ddr": dict(ports="input clk, input rst, input p, input [1:0] d, output [1:0] y, output po", freq=25, body=
		# s changes between the testbench's clock edges: the stimulus and the DDR clock must not change at the same time, zero delay would make that a race
		"reg s = 0; always @(negedge clk) s <= ~s;\nIDDRXE ri (.D(p), .SCLK(s), .RST(rst), .Q0(y[0]), .Q1(y[1]));\n"
		"ODDRXE ro (.D0(d[0]), .D1(d[1]), .SCLK(s), .RST(rst), .Q(po));"),
	"latch": dict(ports="input clk, input en, input [3:0] d, output [3:0] q, output [3:0] c", freq=25, cfg="XO_LATCH=1", body=
		"reg [3:0] l; always @* if (en) l = d;\nreg [3:0] r = 0; always @(posedge clk) r <= r + l;\nassign q = l, c = r;"),
	"dcm": dict(ports="input clk, input sel, input rst, output [7:0] q", freq=25, body=
		"reg s = 0; always @(posedge clk) s <= ~s;\nwire c; DCMA m (.CLK0(clk), .CLK1(s), .SEL(sel), .DCMOUT(c));\n"
		"reg [7:0] r = 0; always @(posedge c) if (rst) r <= 0; else r <= r + 1;\nassign q = r;"),
}


def pads(part):
	"""pins by side, without those with a configuration or JTAG function; the first clock pin"""
	_, pkg, die = part
	db = json.load(open(f"{DB}/{die}/iodb.json"))
	func = {(m["row"], m["col"], m["pio"]): m.get("function", "") for m in db["pio_metadata"]}
	mr, mc = max(m["row"] for m in db["pio_metadata"]), max(m["col"] for m in db["pio_metadata"])
	sides, clock = {}, None
	for pin, p in sorted(db["packages"][pkg].items()):
		f = func.get((p["row"], p["col"], p["pio"]), "")
		sd = "T" if p["row"] == 0 else "B" if p["row"] == mr else "L" if p["col"] == 0 else "R" if p["col"] == mc else None
		if re.search(r"TMS|TCK|TDI|TDO|JTAGENB|PROGRAMN|INITN|DONE|CCLK|MCLK|SN|SI/|SO/|CSSPI|SCL|SDA|TSALL", f) or not sd:
			continue
		if "PCLK" in f and clock is None:
			clock = pin
		sides.setdefault(sd, []).append(pin)
	return sides, clock


def port_bits(ports):
	res = []
	for m in re.finditer(r"(input|output|inout)\s*(\[(\d+):0\])?\s*(\w+)", ports):
		if m.group(3):
			res += [f"{m.group(4)}[{i}]" for i in range(int(m.group(3)) + 1)]
		else:
			res.append(m.group(4))
	return res


for name, d in DESIGNS.items():
	for fam, part in PARTS.items():
		if name == "pll":
			part = PLL_PARTS.get(fam, part)
		dev, pkg, _ = part
		w = os.path.join(ROOT, "designs", f"xp_{name}_{fam}")
		os.makedirs(w, exist_ok=True)
		top = "top"
		body = d["body"].replace("OSCH", "OSCJ") if fam == "xo3d" else d["body"]	# the oscillator of XO3D
		with open(os.path.join(w, "top.v"), "w", newline="\n") as f:
			f.write(f"// generated by scripts/gen_machxo_cells.py\nmodule {top}({d['ports']});\n{body}\nendmodule\n")
		cfg = [f"TOP={top}", f"FREQ={d['freq']}", 'SRCS="top.v"', "CLK=clk", "FAMILY=machxo2", f"YFAM={fam}", f"DEVICE={dev}", f"PACKAGE={pkg}"]
		if d.get("opts"):
			cfg.append(f'PNR_OPTS="{d["opts"]}"')
		if d.get("cfg"):
			cfg.append(d["cfg"])
		with open(os.path.join(w, "design.cfg"), "w", newline="\n") as f:
			f.write("\n".join(cfg) + "\n")
		sides, clock = pads(part)
		pool = [p for s in sorted(sides, key=lambda s: -len(sides[s])) for p in sides[s] if p != clock]
		with open(os.path.join(w, "pins.lpf"), "w", newline="\n") as f:
			for b in port_bits(d["ports"]):
				pin = clock if b == "clk" else pool.pop(0)
				f.write(f'LOCATE COMP "{b}" SITE "{pin}";\nIOBUF PORT "{b}" IO_TYPE=LVCMOS33;\n')
# LCMXO2-256 and 640: logic and left side pads are all the database has routing bits for, and no clock network: a counter on the fabric's routing
FAB = "reg [3:0] r = 0; always @(posedge clk) if (rst) r <= 0; else if (en) r <= r + d;\nassign q = r;"
FABC = ("reg [7:0] c = 0; always @(posedge clk) if (rst) c <= 0; else c <= c + 1;\nreg [3:0] m [0:15]; integer i; initial for (i = 0; i < 16; i = i + 1) m[i] = 0;\n"
	"always @(posedge clk) if (en) m[c[3:0]] <= {d, d};\nassign q = m[c[7:4]] ^ c[3:0];")
for kind, FAB, fam, part in [(k, b, f, p) for k, b in (("fab", FAB), ("fabc", FABC)) for f, p in {"xo256": ("LCMXO2-256HC-6TG100C", "TQFP100", "MachXO2/LCMXO2-256"), "xo640": ("LCMXO2-640HC-6TG100C", "TQFP100", "MachXO2/LCMXO2-640")}.items()]:
	dev, pkg, _ = part
	w = os.path.join(ROOT, "designs", f"xp_{kind}_{fam}")
	os.makedirs(w, exist_ok=True)
	ports = "input clk, input rst, input en, input [1:0] d, output [3:0] q"
	with open(os.path.join(w, "top.v"), "w", newline="\n") as f:
		f.write(f"// generated by scripts/gen_machxo_cells.py\nmodule top({ports});\n{FAB}\nendmodule\n")
	with open(os.path.join(w, "design.cfg"), "w", newline="\n") as f:
		f.write("\n".join(["TOP=top", "FREQ=25", 'SRCS="top.v"', "CLK=clk", "FAMILY=machxo2", "YFAM=xo2", f"DEVICE={dev}", f"PACKAGE={pkg}"]) + "\n")
	# only pads in tiles with routing bits in the database
	db = json.load(open(f"{DB}/{part[2]}/iodb.json"))
	grid = json.load(open(f"{DB}/{part[2]}/tilegrid.json"))
	rows = {int(re.match(r"PL(\d+):", k).group(1)) for k in grid if re.match(r"PL\d+:PIC_L[01](_VREF3)?$", k)}
	if fam == "xo640":
		rows = {int(re.match(r"PL(\d+):", k).group(1)) for k in grid if re.match(r"PL\d+:PIC_L1$", k)}
	sides, _ = pads(part)
	pool = [p for p in sides["L"] if db["packages"][pkg][p]["row"] in rows]
	with open(os.path.join(w, "pins.lpf"), "w", newline="\n") as f:
		for b in port_bits(ports):
			pin = pool.pop(0)
			f.write(f'LOCATE COMP "{b}" SITE "{pin}";\nIOBUF PORT "{b}" IO_TYPE=LVCMOS33;\n')
print("ok")

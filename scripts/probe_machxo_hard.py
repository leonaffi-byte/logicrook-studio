#!/usr/bin/env python3
# probe_machxo_hard.py <work dir> <out.txt> [filter ...]   (WSL) the hard cells of patches/nextpnr-machxo2 on one part of each of the
# 11 working dies: one small design per cell through Yosys, nextpnr-machxo2 and ecppack, on the chip side each cell needs. A line
# per die and probe: ok (the setting named by EVIDENCE is in the configuration and it packs) or the stage and first error. This
# proves that the bits exist and that the tools write them, nothing about silicon. Env: NEXTPNR_XO, ECPPACK, YOSYS_LATTICE, JOBS.
import json, os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

NP = os.environ.get("NEXTPNR_XO", "/opt/par/machxo-nexus/bin/nextpnr-machxo2")
PACK = os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack")
Y = os.environ.get("YOSYS_LATTICE", "/opt/yosys-new/bin/yosys")
DB = "/opt/lattice-oss/share/trellis/database"
HERE = os.path.dirname(os.path.abspath(__file__))
BB = os.path.join(HERE, "..", "lib", "machxo", "prims_bb.v")
LATCH = os.path.join(HERE, "..", "lib", "machxo", "latches_map.v")
PARTS = [
	("LCMXO2-1200HC-6TG144C", "xo2", "TQFP144", "MachXO2/LCMXO2-1200"),
	("LCMXO2-2000HC-6TG144C", "xo2", "TQFP144", "MachXO2/LCMXO2-2000"),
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
CTR = "reg [7:0] c = 0; always @(posedge clk) c <= c + 1; "
# name -> (chip side and pad of the port "p": L R T B + A or C, or "" anywhere; Verilog body; port list extra; evidence regex; nextpnr options)
IOP = "input clk, input [3:0] a, output [3:0] y"
IREG = "wire i; IB b (.I(p), .O(i)); IFS1P3DX r (.D(i), .SP(a[0]), .SCLK(clk), .CD(a[1]), .Q(y[0])); assign y[3:1] = 0;"
OREG = "wire o; OFS1P3DX r (.D(a[0]), .SP(a[1]), .SCLK(clk), .CD(a[2]), .Q(o)); OB b (.I(o), .O(p)); assign y = 0;"
TREG = "wire t; OFS1P3DX r (.D(a[0]), .SP(a[1]), .SCLK(clk), .CD(a[2]), .Q(t)); OBZ b (.I(a[3]), .T(t), .O(p)); assign y = 0;"
IDDR = "wire i; IB b (.I(p), .O(i)); IDDRXE r (.D(i), .SCLK(clk), .RST(a[0]), .Q0(y[0]), .Q1(y[1])); assign y[3:2] = 0;"
ODDR = "wire o; ODDRXE r (.D0(a[0]), .D1(a[1]), .SCLK(clk), .RST(a[2]), .Q(o)); OB b (.I(o), .O(p)); assign y = 0;"
PROBES = {}
GIN = "wire i, e, s; IB b (.I(p), .O(i)); ECLKSYNCA es (.ECLKI(clk), .STOP(1'b0), .ECLKO(e)); CLKDIVC #(.DIV(\"{div}\")) cd (.RST(1'b0), .CLKI(e), .ALIGNWD(a[1]), .CDIVX(s)); "
GOUT = "wire o, e, s; ECLKSYNCA es (.ECLKI(clk), .STOP(1'b0), .ECLKO(e)); CLKDIVC #(.DIV(\"{div}\")) cd (.RST(1'b0), .CLKI(e), .ALIGNWD(1'b0), .CDIVX(s)); "
for s in "LRTB":
	PROBES[f"IFS1P3DX_{s}"] = (s + "A", "input", IREG, r"IOLOGICA\.FF\.INREGMODE FF", ["--xo2-ioff"])
	PROBES[f"OFS1P3DX_{s}"] = (s + "A", "output", OREG, r"PIOA\.DATAMUX_OREG IOLDO", ["--xo2-ioff"])
	PROBES[f"OFS1P3DX_tri_{s}"] = (s + "A", "output", TREG, r"PIOA\.TRIMUX_TSREG IOLTO", ["--xo2-ioff"])
	PROBES[f"IDDRXE_{s}"] = (s + "A", "input", IDDR, r"IOLOGICA\.MODE IDDR_ODDR", [])
	PROBES[f"ODDRXE_{s}"] = (s + "A", "output", ODDR, r"PIOA\.DATAMUX_ODDR IOLDO", [])
PROBES.update({
	# gearing as the vendor flow requires it: ECLK from an ECLKSYNCA, SCLK from its CLKDIVC, an input's ALIGNWD on the CLKDIVC too
	"IDDRX2E": ("BA", "input", GIN.format(div="2.0") + "IDDRX2E r (.D(i), .ECLK(e), .SCLK(s), .RST(a[0]), .ALIGNWD(a[1]), .Q0(y[0]), .Q1(y[1]), .Q2(y[2]), .Q3(y[3]));", r"IOLOGICA\.MODE IDDR2", []),
	"ODDRX2E": ("TA", "output", GOUT.format(div="2.0") + "ODDRX2E r (.D0(a[0]), .D1(a[1]), .D2(a[2]), .D3(a[3]), .ECLK(e), .SCLK(s), .RST(1'b0), .Q(o)); OB b (.I(o), .O(p)); assign y = 0;", r"IOLOGICA\.MODE ODDR2", []),
	"IDDRX4B": ("BA", "input", GIN.format(div="4.0") + "wire [3:0] h; IDDRX4B r (.D(i), .ECLK(e), .SCLK(s), .RST(a[0]), .ALIGNWD(a[1]), .Q0(y[0]), .Q1(y[1]), .Q2(y[2]), .Q3(y[3]), .Q4(h[0]), .Q5(h[1]), .Q6(h[2]), .Q7(h[3]));", r"IOLOGICA\.IDDR4\.LVDS71 NO", []),
	"ODDRX4B": ("TA", "output", GOUT.format(div="4.0") + "ODDRX4B r (.D0(a[0]), .D1(a[1]), .D2(a[2]), .D3(a[3]), .D4(a[0]), .D5(a[1]), .D6(a[2]), .D7(a[3]), .ECLK(e), .SCLK(s), .RST(1'b0), .Q(o)); OB b (.I(o), .O(p)); assign y = 0;", r"IOLOGICA\.ODDR4\.LVDS71 NO", []),
	"IDDRX71A": ("BA", "input", GIN.format(div="3.5") + "wire [2:0] h; IDDRX71A r (.D(i), .ECLK(e), .SCLK(s), .RST(a[0]), .ALIGNWD(a[1]), .Q0(y[0]), .Q1(y[1]), .Q2(y[2]), .Q3(y[3]), .Q4(h[0]), .Q5(h[1]), .Q6(h[2]));", r"IOLOGICA\.IDDR4\.LVDS71 YES", []),
	"ODDRX71A": ("TA", "output", GOUT.format(div="3.5") + "ODDRX71A r (.D0(a[0]), .D1(a[1]), .D2(a[2]), .D3(a[3]), .D4(a[0]), .D5(a[1]), .D6(a[2]), .ECLK(e), .SCLK(s), .RST(1'b0), .Q(o)); OB b (.I(o), .O(p)); assign y = 0;", r"IOLOGICA\.ODDR4\.LVDS71 YES", []),
	"DELAYE": ("BA", "input", 'wire i; IB b (.I(p), .O(i)); DELAYE #(.DEL_MODE("USER_DEFINED"), .DEL_VALUE(5)) r (.A(i), .Z(y[0])); assign y[3:1] = 0;', r"IOLOGICA\.DELAY\.DEL_VALUE", []),
	"DELAYE_iddr": ("BA", "input", 'wire i, d; IB b (.I(p), .O(i)); DELAYE #(.DEL_MODE("USER_DEFINED"), .DEL_VALUE(5)) r (.A(i), .Z(d)); IDDRXE q (.D(d), .SCLK(clk), .RST(1\'b0), .Q0(y[0]), .Q1(y[1])); assign y[3:2] = 0;', r"IOLOGICA\.DELAY\.DEL_VALUE", []),
	"SP8KC": ("", "", "SP8KC #(.DATA_WIDTH(9)) u (.DI0(a[0]), .AD3(a[1]), .AD4(a[2]), .CLK(clk), .CE(1'b1), .OCE(1'b1), .WE(a[3]), .RST(1'b0), .CS0(1'b0), .CS1(1'b0), .CS2(1'b0), .DO0(y[0])); assign y[3:1] = 0;", r"EBR\.MODE DP8KC", []),
	"FIFO8KB": ("", "", "FIFO8KB #(.DATA_WIDTH_W(9), .DATA_WIDTH_R(9)) u (.DI0(a[0]), .CSW0(1'b1), .CSW1(1'b1), .CSR0(1'b1), .CSR1(1'b1), .WE(a[1]), .RE(a[2]), .ORE(1'b1), .CLKW(clk), .CLKR(clk), .RST(a[3]), .RPRST(1'b0), .FULLI(1'b0), .EMPTYI(1'b0), .DO0(y[0])); assign y[3:1] = 0;", r"EBR\.MODE FIFO8KB", []),
	# the flags: the routing database has no arcs from these pins, expected to fail until they are fuzzed
	"FIFO8KB_flags": ("", "", "FIFO8KB #(.DATA_WIDTH_W(9), .DATA_WIDTH_R(9)) u (.DI0(a[0]), .CSW0(1'b1), .CSW1(1'b1), .CSR0(1'b1), .CSR1(1'b1), .WE(a[1]), .RE(a[2]), .ORE(1'b1), .CLKW(clk), .CLKR(clk), .RST(a[3]), .RPRST(1'b0), .FULLI(1'b0), .EMPTYI(1'b0), .DO0(y[0]), .EF(y[1]), .FF(y[2])); assign y[3] = 0;", r"EBR\.MODE FIFO8KB", []),
	"START": ("", "", "START u (.STARTCLK(clk)); " + CTR + "assign y = c[3:0];", r"START\.STARTCLK", []),
	"TSALL": ("", "", "TSALL u (.TSALL(a[0])); " + CTR + "assign y = c[3:0];", r"TSALL\.MODE TSALL", []),
	"DCMA": ("", "", "wire o; DCMA u (.CLK0(clk), .CLK1(a[0]), .SEL(a[1]), .DCMOUT(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;", r"DCM\d\.MODE DCMA", []),
	"PCNTR": ("", "", 'PCNTR #(.TIMEOUT("USER"), .WAKEUP("USER"), .BGOFF("FALSE"), .POROFF("TRUE")) u (.USERTIMEOUT(a[0]), .USERSTDBY(a[1]), .CLRFLAG(a[2]), .STDBY(y[0]), .SFLAG(y[1]), .STOP(y[2])); assign y[3] = 0;', r"PCNTR\.TIMEOUT USER", []),
	# its clock pin: no way into it in the routing database, expected to fail until it is fuzzed
	"PCNTR_clk": ("", "", 'PCNTR #(.TIMEOUT("USER"), .WAKEUP("USER"), .BGOFF("FALSE"), .POROFF("TRUE")) u (.CLK(clk), .USERTIMEOUT(a[0]), .USERSTDBY(a[1]), .CLRFLAG(a[2]), .STDBY(y[0]), .SFLAG(y[1]), .STOP(y[2])); assign y[3] = 0;', r"PCNTR\.TIMEOUT USER", []),
	"SEDFA": ("", "", 'SEDFA #(.SED_CLK_FREQ("3.17"), .CHECKALWAYS("ENABLED")) u (.SEDENABLE(a[0]), .SEDSTART(a[1]), .SEDFRCERR(a[2]), .SEDDONE(y[0]), .SEDINPROG(y[1]), .SEDERR(y[2])); assign y[3] = 0;', r"SED\.MODE SEDFA", []),
	"JTAGF": ("", "", "JTAGF u (.JTDO1(a[0]), .JTDO2(a[1]), .JTCK(y[0]), .JTDI(y[1]), .JSHIFT(y[2]), .JUPDATE(y[3]));", r"JTAG\.ER1", []),
	"ECLKSYNCA": ("", "", 'wire o, c; ECLKSYNCA u (.ECLKI(clk), .STOP(a[0]), .ECLKO(o)); CLKDIVC #(.DIV("2.0")) d (.RST(1\'b0), .CLKI(o), .ALIGNWD(1\'b0), .CDIVX(c)); reg [3:0] q = 0; always @(posedge c) q <= q + 1; assign y = q;', r"[TB]ECLKSYNC\d\.MODE ECLKSYNCA", []),
	"ECLKBRIDGECS": ("", "", 'wire o, e, c; ECLKBRIDGECS u (.CLK0(clk), .CLK1(a[0]), .SEL(a[1]), .ECSOUT(o)); ECLKSYNCA v (.ECLKI(o), .STOP(1\'b0), .ECLKO(e)); CLKDIVC #(.DIV("2.0")) d (.RST(1\'b0), .CLKI(e), .ALIGNWD(1\'b0), .CDIVX(c)); reg [3:0] q = 0; always @(posedge c) q <= q + 1; assign y = q;', r"ECLKBRIDGECS\d\.MODE", []),
	"CLKDIVC": ("", "", 'wire o; CLKDIVC #(.DIV("2.0")) u (.RST(1\'b0), .CLKI(clk), .ALIGNWD(1\'b0), .CDIVX(o)); reg [3:0] q = 0; always @(posedge o) q <= q + 1; assign y = q;', r"CLKDIV\d\.DIV", []),
	"DQSDLLC": ("", "", "DQSDLLC r (.RST(a[0]), .UDDCNTLN(a[1]), .FREEZE(a[2]), .LOCK(y[0])); assign y[3:1] = 0;", r"DQSDLL\.MODE DQSDLLC", []),
	# its clock pin: no way into it in the routing database, expected to fail until it is fuzzed
	"DQSDLLC_clk": ("", "", "DQSDLLC r (.CLK(clk), .RST(a[0]), .UDDCNTLN(a[1]), .FREEZE(a[2]), .LOCK(y[0])); assign y[3:1] = 0;", r"DQSDLL\.MODE DQSDLLC", []),
	"latch": ("", "", "reg [3:0] q; always @* if (a[0]) q = a; assign y = q;", r"REGMODE LATCH", []),
	"bank_33": ("", "", CTR + "assign y = c[3:0];", r"BANK\.VCCIO 3\.3", []),
})
for b, (t, v) in {"25": ("LVCMOS25", "2.5"), "18": ("LVCMOS18", "1.8"), "15": ("LVCMOS15", "1.5"), "12": ("LVCMOS12", "1.2")}.items():
	PROBES["bank_" + b] = ("", "", CTR + "assign y = c[3:0];", r"BANK\.VCCIO " + re.escape(v), [], t)
# the pad needed by a cell without its own side: IDDRX2E on the bottom
SIDE_OF = {}


def sh(cmd, cwd, log):
	with open(log, "w") as f:
		return subprocess.run(["prlimit", "--core=0"] + cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT).returncode


def first_error(log):
	text = open(log, errors="replace").read()
	for pat in (r"what\(\):\s*(.*)", r"(ERROR.*)", r"(cannot set \S+)", r"(.*(?:[Ee]rror|not found|unsupported|ssert).*)"):
		m = re.search(pat, text)
		if m:
			return re.sub(r"\s+", " ", m.group(1).strip())[:170]
	return "(no message)"


def pads(part):
	"""pins by side and pad letter; a pin with a configuration or JTAG function is not used; the first in pin order"""
	_, _, pkg, die = part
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
		sides.setdefault(sd + p["pio"], []).append(pin)
	return sides, clock


def run(work, part, name):
	spec = PROBES[name]
	side, d, body, ev, opts = spec[:5]
	iotype = spec[5] if len(spec) > 5 else "LVCMOS33"
	if name in SIDE_OF:
		side, d = SIDE_OF[name]
	dev, yf, pkg, die = part
	W = os.path.join(work, dev, name)
	shutil.rmtree(W, ignore_errors=True)
	os.makedirs(W)
	ports = IOP + (f", {d} p" if d else "")
	open(W + "/t.v", "w").write(f"module top({ports});\n{body}\nendmodule\n")
	syn = f'read_verilog -lib "{BB}"; read_verilog t.v; synth_lattice -family {yf} -top top -json t.json'
	if name == "latch":
		syn = f'read_verilog -lib "{BB}"; read_verilog t.v; hierarchy -top top; proc; techmap -map "{LATCH}" t:$dlatch; synth_lattice -family {yf} -top top -json t.json'
	if sh([Y, "-q", "-p", syn], W, W + "/yosys.log"):
		return "yosys", first_error(W + "/yosys.log")
	sides, clock = pads(part)
	if side and side not in sides:
		return "n/a", f"no pad {side} in {pkg}"
	used = set()
	lp = []
	def take(net, wanted=None):
		for k in ([wanted] if wanted else sorted(sides)):
			for pin in sides.get(k, []):
				if pin not in used:
					used.add(pin)
					lp.append(f'LOCATE COMP "{net}" SITE "{pin}";\nIOBUF PORT "{net}" IO_TYPE={"LVCMOS33" if not name.startswith("bank_") or net == "clk" or net.startswith("a") else iotype};\n')
					return
		raise RuntimeError("out of pads")
	if d:
		take("p", side)
	used.add(clock)
	lp.append(f'LOCATE COMP "clk" SITE "{clock}";\nIOBUF PORT "clk" IO_TYPE=LVCMOS33;\n')
	if name.startswith("bank_") and iotype != "LVCMOS33":	# a bank of its own for the outputs under test, inputs elsewhere
		bank = {}
		db = json.load(open(f"{DB}/{die}/iodb.json"))
		bk = {(m["row"], m["col"], m["pio"]): m["bank"] for m in db["pio_metadata"]}
		for k, pins in sides.items():
			for pin in pins:
				p = db["packages"][pkg][pin]
				bank.setdefault(bk[(p["row"], p["col"], p["pio"])], []).append(pin)
		clkbank = next(b for b, ps in bank.items() if clock in ps)
		oth = next(b for b in sorted(bank) if b != clkbank and len(bank[b]) >= 4)
		for i in range(4):
			used.add(bank[oth][i])
			lp.append(f'LOCATE COMP "y[{i}]" SITE "{bank[oth][i]}";\nIOBUF PORT "y[{i}]" IO_TYPE={iotype};\n')
		rest = [p for b in sorted(bank) if b != oth for p in bank[b] if p not in used]
		for i in range(4):
			used.add(rest[i])
			lp.append(f'LOCATE COMP "a[{i}]" SITE "{rest[i]}";\nIOBUF PORT "a[{i}]" IO_TYPE=LVCMOS33;\n')
	else:
		for i in range(4):
			take(f"a[{i}]")
			take(f"y[{i}]")
	open(W + "/t.lpf", "w").write("".join(lp))
	if sh([NP, "--device", dev, "--lpf", "t.lpf", "--json", "t.json", "--textcfg", "t.config", "--seed", "1", "--freq", "12", "--timing-allow-fail"] + opts, W, W + "/nextpnr.log"):
		return "nextpnr", first_error(W + "/nextpnr.log")
	if sh([PACK, "t.config", "t.bit"], W, W + "/ecppack.log"):
		return "ecppack", first_error(W + "/ecppack.log")
	if not re.search(ev, open(W + "/t.config").read()):
		return "ok*", f"builds, but {ev} is not in the configuration"
	shutil.rmtree(W, ignore_errors=True)
	return "ok", ""


def main():
	work, out = sys.argv[1:3]
	flt = sys.argv[3:]
	jobs = []
	for part in PARTS:
		for name in PROBES:
			if flt and not any(x in part[0] or x == name or name.startswith(x + "_") for x in flt):
				continue
			jobs.append((part, name))
	res = {}
	def go(j):
		try:
			res[j[0][0], j[1]] = run(work, j[0], j[1])
		except Exception as e:
			res[j[0][0], j[1]] = ("script", str(e)[:170])
	with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
		list(ex.map(go, jobs))
	with open(out, "w") as f:
		for (p, n), (st, msg) in sorted(res.items(), key=lambda kv: (kv[0][1], kv[0][0])):
			f.write(f"{n} {p} {st} {msg}\n")


main()

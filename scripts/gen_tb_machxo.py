#!/usr/bin/env python3
# gen_tb_machxo.py <ports.json> <top> <clock> [cycles]   generic testbench of check_machxo.sh, from scripts/gen_tb.py with what these parts
# need: CHECK_PULSE=<n> pulses every reset input for 3 cycles every n cycles (a lost reset looks like a working one if the design is reset only
# once at the start); an inout gets a weak pseudo-random driver, so a wrong output enable shows as data; a design without a port named as the
# clock (it runs from its oscillator) still gets the clock that paces the stimulus and the trace. CHECK_RST, CHECK_IGNORE as gen_tb.py.
# CHECK_RST_PORTS="<name> ...": inputs that are active-high resets although not named as one (rst, reset, ..._n).
import json, os, re, sys

ports_json, top, clk = sys.argv[1:4]
cycles = int(sys.argv[4]) if len(sys.argv) > 4 else 20000
rst_cyc = int(os.environ.get("CHECK_RST") or 10)
pulse = int(os.environ.get("CHECK_PULSE") or 0)
rst_ports = set(os.environ.get("CHECK_RST_PORTS", "").split())
ports = json.load(open(ports_json))["modules"][top]["ports"]
ins, outs, ios, rst = [], [], [], []
for name, p in ports.items():
	w = len(p["bits"])
	if p["direction"] == "input" and name != clk:
		m = re.fullmatch(r"(?i)(n?rst|n?reset)(_?n|_?b)?", name)
		if name in rst_ports:
			rst.append((name, w, False))
		elif m:
			rst.append((name, w, bool(m.group(2)) or name.lower().startswith("n")))
		else:
			ins.append((name, w))
	elif p["direction"] == "output":
		outs.append((name, w))
	elif p["direction"] == "inout":
		ios.append((name, w))
assert outs or ios, "no outputs"
o = ["`timescale 1ns / 1ps", "module tb;", f"\treg {clk} = 0;"]
for n, w, low in rst:
	o.append(f"\treg [{w - 1}:0] {n} = {{{w}{{1'b{0 if low else 1}}}}};")
for n, w in ins:
	o.append(f"\treg [{w - 1}:0] {n} = 0;")
for n, w in outs:
	o.append(f"\twire [{w - 1}:0] {n};")
for n, w in ios:
	o.append(f"\twire [{w - 1}:0] {n};")
	o.append(f"\treg [{w - 1}:0] {n}_drv = 0;")
	o.append(f"\tassign (weak1, weak0) {n} = {n}_drv;")
o.append("\treg [63:0] lfsr = 64'h9e3779b97f4a7c15;")
o.append("\tinteger cyc = 0, f;")
conns = ([clk] if clk in ports else []) + [n for n, _, _ in rst] + [n for n, _ in ins] + [n for n, _ in outs] + [n for n, _ in ios]
o.append("\t%s dut (%s);" % (top, ", ".join(f".{c}({c})" for c in conns)))
o.append(f"\talways #10 {clk} = ~{clk};")
o.append('\tinitial f = $fopen("trace.txt");')
record = os.environ.get("FPGAFLOW_RECORD_INPUTS") == "1"
drive = [n for n, p in ports.items() if p["direction"] == "input" and n != clk]
if record and drive:
	o.append('\tinteger __ff_inputs;')
	o.append('\tinitial __ff_inputs = $fopen("inputs.txt", "w");')
o.append(f"\talways @(posedge {clk}) begin")
o.append("\t\tcyc <= cyc + 1;")
for n, w, low in rst:
	act, idle = (0, 1) if low else (1, 0)
	if pulse:
		o.append(f"\t\t{n} <= {{{w}{{(cyc < {rst_cyc} || cyc % {pulse} < 3) ? 1'b{act} : 1'b{idle}}}}};")
	else:
		o.append(f"\t\tif (cyc == {rst_cyc}) {n} <= {{{w}{{1'b{idle}}}}};")
o.append("\t\tlfsr <= {lfsr[62:0], lfsr[63] ^ lfsr[62] ^ lfsr[60] ^ lfsr[59]};")
off = 0
for n, w in ins + [(f"{a}_drv", b) for a, b in ios]:
	o.append("\t\t%s <= {%s};" % (n, ", ".join(f"lfsr[{(off + i) % 64}] ^ lfsr[{(off + 7 * i + 13) % 64}]" for i in reversed(range(w)))))
	off += w
ignore = set(os.environ.get("CHECK_IGNORE", "").split())
traced = [n for n, _ in outs + ios if n not in ignore]
o.append('\t\t$fdisplay(f, "%%0d %s", cyc, %s);' % (" ".join(["%b"] * len(traced)), ", ".join(traced)))
if record:
	if drive:
		o.append('\t\t$fdisplay(__ff_inputs, "%%b", {%s});' % ", ".join(drive))
	o.append('\t\tif (cyc == 63 && $test$plusargs("fpgaflow_prefix")) $finish;')
o.append(f"\t\tif (cyc == {cycles}) begin")
o.append("\t\t\t$fclose(f);")
o.append("\t\t\t$finish;")
o.append("\t\tend")
o.append("\tend")
o.append("endmodule")
print("\n".join(o))

#!/usr/bin/env python3
# gen_tb.py <ports.json> <top> <clock> [cycles]   generic testbench of the functional check (check.sh) for designs
# without their own: pseudo-random inputs every cycle (a reset input is held active for the first CHECK_RST cycles, default
# 10: longer for designs whose registers without reset need more cycles to leave X), all
# outputs written to trace.txt every cycle, except those in CHECK_IGNORE (space-separated, design.cfg: outputs whose
# value the source leaves undefined). ports.json: Yosys write_json of the top module (only the ports are used).
# CHECK_RST_EVERY=n (Nexus): the reset input is also active for two cycles every n cycles: a reset of the wrong kind (asynchronous for synchronous) shows only with a reset in mid run.
# CHECK_PADS=1 (ECP5): every output and inout bit also has a weak pseudo-random driver from the testbench and its resolved value is traced: a pad the design releases has a value the
# trace compares, and a wrong output enable or read-back shows. Without it inout ports are not connected, and a released output is z, which the comparison skips.
import json, os, re, sys

ports_json, top, clk = sys.argv[1:4]
cycles = int(sys.argv[4]) if len(sys.argv) > 4 else 20000
rst_cyc = int(os.environ.get("CHECK_RST") or 10)
rst_every = int(os.environ.get("CHECK_RST_EVERY") or 0)
ports = json.load(open(ports_json))["modules"][top]["ports"]
pads = bool(os.environ.get("CHECK_PADS"))
ins, outs, rst = [], [], []
for name, p in ports.items():
    w = len(p["bits"])
    if p["direction"] == "input" and name != clk:
        m = re.fullmatch(r"(?i)(n?rst|n?reset)(_?n|_?b)?", name)
        if m:
            low = bool(m.group(2)) or name.lower().startswith("n")
            rst.append((name, w, low))
        else:
            ins.append((name, w))
    elif p["direction"] == "output" or (pads and p["direction"] == "inout"):
        outs.append((name, w))
assert outs, "no outputs"
nin = sum(w for _, w in ins)
o = ["`timescale 1ns / 1ps", "module tb;", "\treg %s = 0;" % clk]
for n, w, low in rst:
    o.append("\treg [%d:0] %s = {%d{1'b%d}};" % (w - 1, n, w, 1 if not low else 0))
for n, w in ins:
    o.append("\treg [%d:0] %s = 0;" % (w - 1, n))
for n, w in outs:
    o.append("\twire [%d:0] %s;" % (w - 1, n))
if pads:
    for n, w in outs:
        o.append("\treg [%d:0] %s_tb = 0;" % (w - 1, n))
        o.append("\tassign (weak1, weak0) %s = %s_tb;" % (n, n))
o.append("\treg [63:0] lfsr = 64'h9e3779b97f4a7c15;")
o.append("\tinteger cyc = 0, f;")
conns = [clk] + [n for n, _, _ in rst] + [n for n, _ in ins] + [n for n, _ in outs]
o.append("\t%s dut (%s);" % (top, ", ".join(".%s(%s)" % (c, c) for c in conns)))
o.append("\talways #10 %s = ~%s;" % (clk, clk))
o.append("\tinitial f = $fopen(\"trace.txt\");")
record = os.environ.get("FPGAFLOW_RECORD_INPUTS") == "1"
if record:
    drive = [n for n, p in ports.items() if p["direction"] == "input" and n != clk]
    if drive:
        o.append('\tinteger __ff_inputs;')
        o.append('\tinitial __ff_inputs = $fopen("inputs.txt", "w");')
o.append("\talways @(posedge %s) begin" % clk)
o.append("\t\tcyc <= cyc + 1;")
for n, w, low in rst:
    o.append("\t\tif (cyc == %d) %s <= {%d{1'b%d}};" % (rst_cyc, n, w, 1 if low else 0))
    if rst_every:
        o.append("\t\tif (cyc > %d && cyc %% %d == 0) %s <= {%d{1'b%d}};" % (rst_cyc, rst_every, n, w, 0 if low else 1))
        o.append("\t\tif (cyc > %d && cyc %% %d == 2) %s <= {%d{1'b%d}};" % (rst_cyc, rst_every, n, w, 1 if low else 0))
o.append("\t\tlfsr <= {lfsr[62:0], lfsr[63] ^ lfsr[62] ^ lfsr[60] ^ lfsr[59]};")
off = 0
if ins:
    # enough pseudo-random bits for all inputs: the LFSR repeated, rotated per input
    for n, w in ins:
        bits = " ^ ".join("lfsr[%d]" % ((off + i) % 64) for i in range(1))
        o.append("\t\t%s <= {%s};" % (n, ", ".join("lfsr[%d] ^ lfsr[%d]" % ((off + i) % 64, (off + 7 * i + 13) % 64)
                                                     for i in reversed(range(w)))))
        off += w
if pads:
    for n, w in outs:
        o.append("\t\t%s_tb <= {%s};" % (n, ", ".join("lfsr[%d] ^ lfsr[%d]" % ((off + i) % 64, (off + 11 * i + 29) % 64) for i in reversed(range(w)))))
        off += w
ignore = set(os.environ.get("CHECK_IGNORE", "").split())
traced = [n for n, _ in outs if n not in ignore]
o.append("\t\t$fdisplay(f, \"%%0d %s\", cyc, %s);" % (" ".join(["%b"] * len(traced)), ", ".join(traced)))
if record:
    if drive:
        o.append('\t\t$fdisplay(__ff_inputs, "%%b", {%s});' % ", ".join(drive))
    o.append('\t\tif (cyc == 63 && $test$plusargs("fpgaflow_prefix")) $finish;')
o.append("\t\tif (cyc == %d) begin" % cycles)
o.append("\t\t\t$fclose(f);")
o.append("\t\t\t$finish;")
o.append("\t\tend")
o.append("\tend")
o.append("endmodule")
print("\n".join(o))

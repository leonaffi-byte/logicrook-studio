#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Compare tri-state sources with the netlist that open_tristate hands to the drivers, z included."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_tristate as T


def tool(name, *fallback):
    for base in (os.environ.get("FPGAFLOW_TOOLCHAIN"), ROOT / "toolchain", ROOT.parents[1] / "toolchain"):
        if base and (path := Path(base, "bin", name + ".exe")).is_file():
            return str(path)
    return next((found for n in (name, *fallback) if (found := shutil.which(n))), name)


YOSYS, IVERILOG, VVP = tool("fpgaflow-synth", "yosys"), tool("iverilog"), tool("vvp")
HEAD = "module {}(input clk, input [1:0] s, input [3:0] a, output {} [3:0] y, inout [1:0] io);\n"
REG, NET = HEAD.format("top", "reg"), HEAD.format("top", "wire")
FREE = "assign io = 2'bzz;\n"
# Sources that need the rewrite
CHANGED = dict(
    case=REG + FREE + "always @* case (s) 0: y = a; 1: y = ~a; 2: y = {a[0], a[3:1]}; default: y = 4'bz; endcase endmodule",
    nested=NET + FREE + "assign y = s[0] ? (s[1] ? a : 4'bz) : ~a; endmodule",
    both=NET + FREE + "assign y = s[0] ? (s[1] ? a : 4'bz) : (s[1] ? 4'bz : ~a); endmodule",
    partial=NET + FREE + "assign y = s[0] ? {a[3:2], 2'bz} : a; endmodule",
    mixed=REG + FREE + "always @* begin y = 4'bz; if (s[0]) y[1:0] = a[1:0]; if (s[1]) y[3:1] = ~a[3:1]; end endmodule",
    bidir=NET + "reg [1:0] d; always @* case (s) 1: d = a[1:0]; 2: d = a[3:2]; default: d = 2'bz; endcase\n"
                "assign io = d; assign y = {2'b0, io} ^ a; endmodule",
    sub="module leaf(input [1:0] s, input [3:0] a, output reg [3:0] q); always @* casez (s) 2'b1?: q = a;"
        " 2'b01: q = ~a; default: q = 4'hz; endcase endmodule\n" + NET + FREE + "leaf u(s, a, y); endmodule",
    clocked=REG + FREE + "reg [3:0] n = 5; always @(posedge clk) n <= n + a;\n"
                         "always @* case (s) 3: y = n; 1: y = a; default: y = 4'bz; endcase endmodule",
    memory=REG + FREE + "reg [3:0] m [0:3]; integer i; initial for (i = 0; i < 4; i = i + 1) m[i] = i * 3;\n"
                        "always @(posedge clk) if (a[3]) m[a[1:0]] <= a;\n"
                        "always @* case (s) 0: y = m[a[1:0]]; 1: y = a; default: y = 4'bz; endcase endmodule",
    signed_z=REG + FREE + "always @* case (s) 0: y = a; 1: y = ~a; default: y = 4'sbz; endcase endmodule",
    table=REG + FREE + "always @* case ({s, a}) " + " ".join(
        f"{i}: y = 4'b{'zzzz' if i % 5 == 0 else format(i * 7 % 16, '04b')};" for i in range(64)) + " endcase endmodule",
    picked=REG + FREE + "(* nowrshmsk *) reg [3:0] t; always @* begin t = 4'bz; t[s] = a[0]; end always @* y = t; endmodule",
    wide=NET + FREE + "assign y = s[0] ? a + 1 : s[1] ? 4'bz : ~a; endmodule",
    macro="`define OFF z\n" + REG + FREE + "always @* case (s) 0: y = a; 1: y = ~a; default: y = 4'b`OFF; endcase endmodule",
)
# A register that holds the z. The enable needs a register too.
HELD = dict(
    held=REG + FREE + "always @(posedge clk) y <= s[0] ? a : 4'bz; endmodule",
    keep=REG + FREE + "always @(posedge clk) if (s == 1) y <= a; else if (s == 2) y <= 4'bz; endmodule",
    reset=REG + FREE + "always @(posedge clk or posedge s[1]) if (s[1]) y <= 4'b1zz0; else y <= {a[3:2], 2'b1z}; endmodule",
    start=REG + FREE + "initial y = 4'b0z1z; always @(posedge clk) if (s == 3) y <= a; else if (s == 2) y <= {2'bz, a[1:0]}; endmodule",
    latch=REG + FREE + "always @* if (s[0]) y = s[1] ? a : 4'bz; endmodule",
    gated=NET + FREE + "wire g; reg [1:0] t; assign y[1:0] = t; leaf u(s, a, y[3:2], g);\n"
                       "always @* if (s[0]) t = g ? a[1:0] : 2'bz; endmodule\n"
                       "module leaf(input [1:0] s, input [3:0] a, output reg [1:0] q, output g); assign g = ^a;\n"
                       "always @* if (s[1]) q = a[0] ? a[3:2] : 2'bz; endmodule",
    blank=REG + FREE + "initial y = 4'bz; always @(posedge clk or posedge s[1]) if (s[1]) y <= 4'bz; else if (s[0]) y <= a; endmodule",
    drop=REG + FREE + "always @(posedge clk) if (s == 1) y <= 4'bz; else y <= a[0] ? a : y; endmodule",
    later=REG + FREE + "reg [3:0] t; always @(posedge clk) t <= s[0] ? a : 4'bz;\nalways @* case (s) 0, 1: y = t; 2: y = a; default: y = 4'bz; endcase endmodule",
    pair=NET + FREE + "reg [3:0] t = 4'bz, u = 4'bz; always @(posedge clk) begin t <= s[0] ? a : 4'bz; u <= s[0] ? 4'bz : ~a; end\n"
                      "assign y = t; assign y = u; endmodule",
    joint=NET + FREE + "reg [3:0] t = 4'bz; reg e = 0; always @(posedge clk) begin e <= s[0]; t <= s[0] ? a : 4'bz; end\n"
                       "assign y = t; assign y = e ? 4'bz : s[1] ? ~a : 4'bz; endmodule",
    twoway=NET + "reg [1:0] d; always @(posedge clk) d <= s[0] ? a[1:0] : 2'bz; assign io = d; assign y = {2'b0, io} ^ a; endmodule",
)
# Sources with a constant z on a net. Yosys alone would also give that z to everything that reads the net.
CONSTANT = dict(
    read=NET + FREE + "assign y = {2'b0, io} ^ a; endmodule",
    off=NET + FREE + "assign y = 4'bz; endmodule",
    part=NET + "assign io = {a[0], 1'bz}; assign y = {a[3], 2'bz, a[1] ^ io[0]}; endmodule",
    again=NET + "assign io = 2'bz; assign io = s[0] ? a[1:0] : 2'bz; assign y = io + a; endmodule",
    leaf="module leaf(inout p, input d, output r); assign p = 1'bz; assign r = p ^ d; endmodule\n" + NET +
         "assign io[1] = s[1] ? a[1] : 1'bz; leaf u(io[0], a[0], y[0]); assign y[3:1] = {2'b10, io[1]}; endmodule",
    named=NET + FREE + "wire hiz = 1'bz; wire [3:0] off = {4{hiz}}; assign y = s == 1 ? a : s == 2 ? off : {~a[3:1], hiz}; endmodule",
    back=NET + FREE + "assign y[1:0] = 2'bz; assign y[3:2] = s[0] ? y[1:0] : a[1:0]; endmodule",
    echo=NET + FREE + "assign y = {2'b0, io}; endmodule",
    folded=REG + "assign io = s[0] ? 2'bz : 2'bz;\nalways @* case (s) 0: y = {2'b0, io} ^ a; 1: y = {io[1] ? a[3:2] : 2'bz, a[1:0]}; default: y = 4'bz; endcase endmodule",
    joined=NET + FREE + "reg [3:0] t;\nalways @* case (s) 0: t = a; default: t = 4'bz; endcase\n"
                        "assign y = 4'bz; assign y = s == 2 ? ~a : 4'bz; assign y = t; endmodule",
    alias="module leaf(input [1:0] s, input [3:0] d, output reg [3:0] q); always @* casez (s) 2'b1?: q = d; default: q = 4'bz; endcase endmodule\n" +
          NET + FREE + "reg [3:0] n = 6; always @(posedge clk) n <= n + a; leaf u(s, n, y); endmodule",
    always=REG + FREE + "always @* begin y = 4'bz; if (s[0] & ~s[0]) y = a; end endmodule",
)
# Sources that Yosys already handles, or that hold no floating pin
SAME = dict(
    plain=NET + "assign y = s[0] ? a : 4'bz; endmodule",
    low=NET + "assign y = s[0] ? 4'bz : a; endmodule",
    bufif=NET + "bufif1 b0(y[0], a[0], s[0]), b1(y[1], a[1], s[0]); bufif0 b2(y[2], a[2], s[1]); assign y[3] = a[3]; endmodule",
    casez=REG + "always @* casez (s) 2'b1?: y = a; default: y = ~a; endcase endmodule",
    none=REG + "always @* case (s) 0: y = a; default: y = ~a; endcase endmodule",
)
CASE = "always @* case (s) {}: {} = {}; {}: {} = ~a; default: {} = 4'bz; endcase\n"
# Several drivers on one pin, at most one of them on
SEVERAL = dict(
    two=NET + FREE + "reg [3:0] t, u;\n" + CASE.format(0, "t", "a", 1, "t", "t") + CASE.format(2, "u", "a", 3, "u", "u") +
        "assign y = t; assign y = u; endmodule",
    words=NET + FREE + "assign y = s == 1 ? a : 4'bz; assign y = s == 2 ? ~a : 4'bz; endmodule",
)
# Buses inside the design. The value without a driver is undefined, so each source always has one.
INSIDE = dict(
    bus=NET + "wire [3:0] t; assign t = s[0] ? a : 4'bz; assign t = s[0] ? 4'bz : ~a; assign y = t + 1; endmodule",
    regs=NET + "wire [3:0] t; reg [3:0] u = 4'bz, v = 4'bz; always @(posedge clk) begin u <= s[0] ? a : 4'bz; v <= s[0] ? 4'bz : ~a; end\n"
               "assign t = u; assign t = v; assign y = t ^ a; endmodule",
    deep=NET + FREE + "wire [3:0] t; reg [3:0] u, v;\n" + CASE.format(0, "u", "a", 1, "u", "u") + CASE.format(2, "v", "a", 3, "v", "v") +
         "assign t = u; assign t = v; assign y = s[1] ? t + 1 : 4'bz; endmodule",
)
REFUSED = dict(
    index=(NET + FREE + "wire [3:0] t = {a[3:2], 2'bz}; assign y = {3'b0, t[s]}; endmodule", "index"),
    picked=(REG + FREE + "always @* begin y = 4'bz; y[s] = a[0]; end endmodule", "nowrshmsk"),
    starts=(NET + FREE + "reg [3:0] u = 5, v = 4'bz; always @(posedge clk) begin u <= s[0] ? a : 4'bz; v <= s[0] ? 4'bz : ~a; end\n"
                         "assign y = u; assign y = v; endmodule", "start values"),
    notif0=(NET + FREE + "notif0 g(y[0], a[0], s[0]); assign y[3:1] = 0; endmodule", "notif0"),
    again=(NET + "reg [1:0] d; always @(posedge clk) if (s[0]) d <= s[1] ? a[1:0] : 2'bz; assign io = d; assign y = a; endmodule", "read again"),
    fixed=(NET + FREE + "reg [3:0] t;\n" + CASE.format(0, "t", "a", 1, "t", "t") +
           "assign y = t; assign y = s[0] ? a : ~a; endmodule", "two drivers"),
)
BENCH = """
module bench;
  reg clk = 0; reg [1:0] s; reg [3:0] a; reg [1:0] d, on; integer i, n = 0;
  wire [3:0] y, w; wire [1:0] io, jo;
  assign io = on[0] ? d : 2'bz; assign jo = on[0] ? d : 2'bz;
  top gold(clk, s, a, y, io); fixed gate(clk, s, a, w, jo);
  initial begin
    for (i = 0; i < 1024; i = i + 1) begin
      {on, d, s, a} = i; if (i > 511) {s, a} = $random; #1;
      if (y !== w || io !== jo) begin $display("BAD s=%b a=%b y=%b w=%b io=%b jo=%b", s, a, y, w, io, jo); $finish; end
      n = n + 1; clk = 1; #1 clk = 0; #1;
    end
    $display("OK %0d", n); $finish;
  end
endmodule
"""


def convert(folder, text, verilog=True):
    (folder / "s0.v").write_text(text)
    return T.resolve(YOSYS, folder, ["read_verilog -sv s0.v"], "top", verilog)


class Tristate(unittest.TestCase):
    def check(self, name, text):
        with tempfile.TemporaryDirectory(prefix="open_tristate_") as tmp:
            folder = Path(tmp)
            reads = convert(folder, text)
            self.assertEqual(reads, ["read_verilog resolved.v"], name)
            fixed = (folder / "resolved.v").read_text().replace("module top(", "module fixed(")
            (folder / "all.v").write_text("`timescale 1ns/1ns\n" + text + "\n" + fixed + BENCH)
            subprocess.run([IVERILOG, "-g2012", "-s", "bench", "-o", "t", "all.v"], cwd=folder, check=True)
            self.assertIn("OK 1024", subprocess.run([VVP, "t"], cwd=folder, capture_output=True, text=True).stdout, name)
            # What the drivers run next leaves no z and one buffer per pin.
            subprocess.run([YOSYS, "-q", "-p", "read_json resolved.json; hierarchy -top top; tribuf; opt_clean; write_json last.json"],
                           cwd=folder, check=True)
            module = json.loads((folder / "last.json").read_text())["modules"]["top"]
            buffers = [c["connections"]["Y"] for c in module["cells"].values() if c["type"] == "$tribuf"]
            self.assertEqual(bool(buffers), name not in ("read", "bus", "regs", "echo"), name)
            self.assertFalse(any("z" in b for c in module["cells"].values() for b in c["connections"].values()), name)
            nets = [bit for bits in buffers for bit in bits]
            self.assertEqual(len(nets), len(set(nets)), name)

    def test_changed(self):
        with ThreadPoolExecutor(6) as pool:
            for name, job in [(item[0], pool.submit(self.check, *item)) for item in (CHANGED | HELD | CONSTANT | SEVERAL | INSIDE).items()]:
                with self.subTest(name):
                    job.result()

    def test_same(self):
        for name, text in SAME.items():
            with self.subTest(name), tempfile.TemporaryDirectory(prefix="open_tristate_") as tmp:
                self.assertEqual(convert(Path(tmp), text), ["read_verilog -sv s0.v"])
                self.assertEqual((Path(tmp) / "floating.json").exists(), name != "none")

    def test_sources(self):
        """Included files count, names and comments do not."""
        with tempfile.TemporaryDirectory(prefix="open_tristate_") as tmp:
            folder = Path(tmp)
            (folder / "inc.vh").write_text("always @* case (s) 0: y = a; 1: y = ~a; default: y = 4'bz; endcase\n")
            self.assertEqual(convert(folder, REG + FREE + '`include "inc.vh"\nendmodule'), ["read_verilog resolved.v"])
            self.assertTrue(T.floats(folder, ["read_verilog -sv s0.v"]))
            for text, found in (('`include "inc.vh"\n', True), ('// `include "inc.vh"\n', False), ('`include "none.vh"\n', True),
                                ("wire \\notif0 = 1; // notif0\n", False)):
                (folder / "s0.v").write_text(text)
                self.assertEqual(T.floats(folder, ["read_verilog -sv s0.v"]), found, text)
            (folder / "inc.vh").write_text("notif0 n(y, a, s);\n")
            (folder / "s0.v").write_text('`include "inc.vh"\n')
            with self.assertRaisesRegex(ValueError, "notif0"):
                T.floats(folder, ["read_verilog -sv s0.v"])

    def test_no_outputs(self):
        """Without tri-state outputs a bus inside the design is still fine."""
        for name, text, good in (("bus", INSIDE["regs"], True), ("read", CONSTANT["read"], True), ("case", CHANGED["case"], False),
                                 ("plain", SAME["plain"], False), ("off", CONSTANT["off"], False)):
            with self.subTest(name), tempfile.TemporaryDirectory(prefix="open_tristate_") as tmp:
                folder = Path(tmp)
                (folder / "s0.v").write_text(text)
                if good:
                    T.resolve(YOSYS, folder, ["read_verilog -sv s0.v"], "top", outputs=False)
                else:
                    with self.assertRaisesRegex(ValueError, "not supported on this device"):
                        T.resolve(YOSYS, folder, ["read_verilog -sv s0.v"], "top", outputs=False)

    def test_refused(self):
        for name, (text, words) in REFUSED.items():
            with self.subTest(name), tempfile.TemporaryDirectory(prefix="open_tristate_") as tmp:
                with self.assertRaisesRegex(ValueError, words):
                    convert(Path(tmp), text)


if __name__ == "__main__":
    unittest.main()

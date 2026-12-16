#!/usr/bin/env python3
"""Compare installed Yosys 0.70 compilers and their RAM templates."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


# Template, input bits per slice, slices per primitive, module selection.
MAPS = (
    ("ice40/brams_map.v", 256, 16, "$__ICE40_RAM4K_"),
    ("lattice/brams_map_16kd.v", 288, 64, "$__DP16KD_ $__PDPW16KD_"),
    ("lattice/brams_map_8kc.v", 288, 32, "$__DP8KC_ $__PDPW8KC_"),
    ("lattice/brams_map_nexus.v", 288, 64, "$__NX_DP16K_ $__NX_PDP16K_"),
    ("lattice/lrams_map_nexus.v", 4096, 128, "$__NX_DPSC512K_"),
)

DESIGN = """module top(input [6:0] addr, input clk, input wr, input [8:0] data,
           output [8:0] qa, output [8:0] qb, output [8:0] qc);
  generate if (1) begin : banks
    reg signed [8:0] a [0:127];
    reg [8:0] b [0:127];
    integer i;
    initial begin
      for (i = 0; i < 128; i = i + 1) begin : fill
        a[i] = (i * 37) ^ 9'h101;
        b[127-i] = i;
      end
      a[1] = -4'sd3;
      a[2] = 9'b101xx01z1;
      a[3] = 0;
      a[3][5:2] = 4'b1011;
      if (0) a[4] = 9'h1ff;
      if (1) b[0] = 9'h1ab;
      b[0] = 9'h01d;
    end
    always @(posedge clk)
      if (wr) b[addr] <= data;
    assign qa = a[addr];
    assign qb = b[addr];
  end endgenerate
`ifdef WITH_ENUM
  enum reg [1:0] { OFF, ON } state;
`else
  localparam ON = 1;
`endif
  reg [8:0] c [0:127];
  integer k;
  initial begin
    for (k = 0; k < 128; k = k + 1)
      c[k] = k + ON;
  end
  assign qc = c[addr];
endmodule
"""


def run(exe, work, script):
    # Script files also accommodate parameter values larger than the command line.
    (work / "run.ys").write_text(script, encoding="utf-8")
    env = os.environ.copy()
    env.pop("YOSYS_DATDIR", None)
    result = subprocess.run([exe, "-q", "-s", "run.ys"], cwd=work, env=env,
                            capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError(f"{exe} failed\n{result.stderr.decode(errors='replace')[-2000:]}")


def memory_parameters(exe, work, with_enum):
    (work / "top.sv").write_text(DESIGN, encoding="utf-8")
    define = "-DWITH_ENUM" if with_enum else ""
    run(exe, work, f"""read_verilog -sv -nomem2reg {define} top.sv
hierarchy -top top
proc
opt
memory_collect
write_json result.json
""")
    cells = json.loads((work / "result.json").read_bytes())["modules"]["top"]["cells"]
    memories = {name: cell["parameters"] for name, cell in cells.items()
                if cell["type"] == "$mem_v2"}
    # Check the expected values independently, including signed extension, write
    # ordering, X/Z propagation and iterations on either side of the index cutoff.
    a = [f"{((i * 37) ^ 0x101) & 511:09b}" for i in range(128)]
    a[1:4] = ["111111101", "101xx01z1", "000101100"]
    b = [f"{127 - i:09b}" for i in range(128)]
    b[0] = "000011101"
    c = [f"{i + 1:09b}" for i in range(128)]
    for name, values in (("banks.a", a), ("banks.b", b), ("c", c)):
        if memories[name]["INIT"] != "".join(reversed(values)):
            raise RuntimeError(f"{exe} produced incorrect contents for {name}")
    return memories


def primitive_parameters(exe, work, template, width, count, modules):
    source = exe.parent.parent / "share" / "yosys" / template
    shutil.copyfile(source, work / "map.v")
    # Each parameterization starts with the original template. Test a narrow
    # signed value, a slice boundary, one more bit, and the full physical RAM.
    full = width * count
    values = (None, "17'sh1xz2e", f"{width}'h85a7", f"{width+1}'h17ab",
              f"{full}'h" + "8fa253c1" * (full // 32))
    script = []
    for i, value in enumerate(values):
        script.append("read_verilog map.v")
        if value:
            script.append(f"chparam -set INIT {value} {modules}")
        script.extend([f"write_rtlil {i}.il", "design -reset"])
    run(exe, work, "\n".join(script) + "\n")
    result = {}
    for i in range(len(values)):
        rtlil = (work / f"{i}.il").read_text(encoding="utf-8")
        params = re.findall(r"^    parameter \\(INIT(?:VAL)?_\w+) (.+)$", rtlil, re.M)
        if len(params) != count * len(modules.split()):
            raise RuntimeError(f"Missing RAM parameters for {template}, case {i}")
        result[i] = params
    if result[0] == result[4]:
        raise RuntimeError(f"INIT override had no effect on {template}")
    return result


def compare(compilers, check, *args):
    outputs = []
    for exe in compilers:
        with tempfile.TemporaryDirectory() as directory:
            outputs.append(check(exe, Path(directory), *args))
    for key in outputs[0].keys() | outputs[1].keys():
        if outputs[0].get(key) != outputs[1].get(key):
            raise RuntimeError(f"{check.__name__} differs for {args[0]}, case {key}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    compilers = [path.resolve(strict=True) for path in (args.reference, args.candidate)]
    for with_enum in (False, True):
        compare(compilers, memory_parameters, with_enum)
    print("Memory parameters and contents matched with and without an enum.", flush=True)
    for entry in MAPS:
        compare(compilers, primitive_parameters, *entry)
        print(f"{entry[0]} matched for all five INIT cases.", flush=True)


if __name__ == "__main__":
    main()

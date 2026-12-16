#!/usr/bin/env python3
"""Exercise on-demand Artix-7 library selection against full Yosys synthesis."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "results/artix7/fixtures"


def cases():
    yield "logic", "module top(input a,b, output q); assign q=a^b; endmodule", set(), "LUT2"
    yield "builtin", "module top(input a, output q); INV inv(.I(a),.O(q)); endmodule", set(), "INV"
    # A library reference survives elaboration in a generated child module.
    yield "extra", """
module receiver(input a,b, output q);
    generate if (1) begin: pads
        IBUFDS pad(.I(a),.IB(b),.O(q));
    end endgenerate
endmodule
module top(input a,b, output q);
    receiver r(a,b,q);
endmodule
""", {"extra"}, "IBUFDS"
    block = (FIXTURES / "bram.v").read_text(encoding="utf-8")
    lut = (FIXTURES / "lram.v").read_text(encoding="utf-8")
    yield "block", block.replace("module bram", "module top"), {"block"}, "RAMB18E1"
    yield "lut", lut.replace("module lram", "module top"), {"lut"}, "RAM64X1S"
    yield "mixed", block + lut + """
module top(input clk,we, input [9:0] addr, input [15:0] din, output [23:0] dout);
    bram b(clk,we,addr,din,dout[15:0]);
    wire [7:0] data;
    lram l(clk,we,addr[5:0],din[7:0],data);
    assign dout[23:16] = data ^ din[7:0];
endmodule
""", {"lut", "block"}, "RAMB18E1"
    yield "missing", "module top(input a, output q); DOES_NOT_EXIST cell_x(a,q); endmodule", {"extra"}, None


def run(exe, folder, mode, source, needed, primitive):
    (folder / "case.v").write_text(source, encoding="ascii")
    options = ""
    if mode != "reference":
        options = "scratchpad -set fpgaflow.xc7.fast 1; "
        if mode == "prepared":
            options += "scratchpad -set fpgaflow.xc7.precompiled 1; "
    if mode == "override":
        options += "scratchpad -set synth_xilinx.abc9.W 375; "
    width = "-nowidelut " if mode == "narrow" else ""
    script = ("read_verilog case.v; hierarchy -top top; " + options +
              f"synth_xilinx -family xc7 -top top {width}-noiopad; check -assert; "
              "delete =A:blackbox=1 =A:top %d =c:* %M %d; write_json design.json")
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder),
               PATH=str(exe.parent) + os.pathsep + os.environ["PATH"])
    # ABC on Windows needs a space-free temporary path.
    if os.name == "nt" and " " in str(folder):
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(str(folder), buf, len(buf))
        if not 0 < n < len(buf) or " " in buf.value:
            raise RuntimeError("Use a temporary path without spaces")
        env.update(TEMP=buf.value, TMP=buf.value, TMPDIR=buf.value)
    process = subprocess.run([exe, "-Q", "-p", script], cwd=folder, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    log = process.stdout.decode("utf-8", errors="replace")
    (folder / (mode + ".log")).write_text(log, encoding="utf-8")
    loaded = set()
    if "cells_xtra.v" in log or "Input filename: xc7_xtra.il" in log:
        loaded.add("extra")
    if "lutrams_xc5v_map.v" in log:
        loaded.add("lut")
    if "brams_xc6v_map.v" in log:
        loaded.add("block")
    expected = needed if mode != "reference" or primitive is None else {"extra", "lut", "block"}
    if loaded != expected or ("Input filename: xc7_xtra.il" in log) != (mode == "prepared" and "extra" in needed):
        raise ValueError(f"{folder.name} {mode} loaded {loaded}, expected {expected}\n{log[-600:]}")
    if primitive is None:
        if process.returncode == 0 or "DOES_NOT_EXIST" not in log or "ERROR:" not in log:
            raise ValueError("Invalid instance did not fail the hierarchy check")
        return None
    if process.returncode != 0:
        raise RuntimeError(log[-800:])
    if folder.name == "mixed":
        delay = {"reference": 300, "override": 375, "narrow": 300}.get(mode, 450)
        if f"&if -W {delay} " not in log:
            raise ValueError(f"{mode} did not use the expected ABC9 wire delay {delay}")
    modules = json.loads((folder / "design.json").read_bytes())["modules"]
    cells = [c for m in modules.values() if m.get("attributes", {}).get("blackbox", "0").endswith("0")
             for c in m["cells"].values()]
    kinds = Counter(c["type"] for c in cells)
    if primitive not in kinds:
        raise ValueError(f"{folder.name} {mode} missing {primitive} in {kinds}")
    # Compare encoded RAM contents, widths, polarities and all primitive parameters.
    return Counter((c["type"], json.dumps(c["parameters"], sort_keys=True)) for c in cells)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    args = parser.parse_args()
    tools = args.toolchain.resolve()
    exe = tools / "bin" / ("fpgaflow-synth.exe" if os.name == "nt" else "fpgaflow-synth")
    with tempfile.TemporaryDirectory(prefix="xc7-libs-") as tmp:
        for name, source, needed, primitive in cases():
            folder = Path(tmp) / name
            folder.mkdir()
            shutil.copyfile(tools / "xc7-library/cells_xtra.il", folder / "xc7_xtra.il")
            modes = ["reference", "prepared", "verilog"]
            if name == "mixed":
                modes.extend(["override", "narrow"])
            results = [run(exe, folder, mode, source, needed, primitive) for mode in modes]
            if any(value != results[0] for value in results[1:]):
                raise ValueError(f"Primitive inventory or parameters changed for {name}")
            print(name, "passed")


if __name__ == "__main__":
    main()

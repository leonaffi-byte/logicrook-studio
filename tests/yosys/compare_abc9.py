"""Check ABC9 mapping, output forwarding and executable overrides in two Yosys builds."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


DESIGN = """module top(input [31:0] a, b, input clk, output reg [31:0] q);
  always @(posedge clk) q <= (a + b) ^ (b << 2);
endmodule
"""


def exercise(exe, root):
    def run(setting=""):
        with tempfile.TemporaryDirectory(dir=root, prefix="working dir ") as tmp:
            work = Path(tmp)
            (work / "example.v").write_text(DESIGN, encoding="ascii")
            script = (
                "read_verilog example.v; hierarchy -top top; "
                + setting
                + "synth_ice40 -top top -abc9 -dff; select top; "
                # Technology library paths depend on where the tool is installed.
                "setattr -unset src; write_json -selected check.json"
            )
            proc = subprocess.run(
                [exe, "-p", script], cwd=work, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, timeout=60,
                env=dict(os.environ, FPGAFLOW_COMPACT_JSON="1"),
            )
            log = proc.stdout.decode(errors="replace")
            result = work / "check.json"
            if not setting:
                if proc.returncode or not result.is_file():
                    raise RuntimeError(log[-2000:])
                commands = [s.strip() for s in log.splitlines() if s.startswith("ABC: + ")]
                if "ABC: + &verify -s" not in commands or "ABC: Networks are equivalent" not in log:
                    raise RuntimeError(f"Missing mapping or verification output from {exe}")
                return result.read_bytes(), commands
            if not proc.returncode or result.exists():
                raise RuntimeError(f"Expected ABC9 failure for {setting}")
            return log

    mapped = run()
    bad = run("scratchpad -set abc9.script +invalid_fpgaflow_pass; ")
    if "ABC: ** cmd error:" not in bad or "invalid_fpgaflow_pass" not in bad:
        raise RuntimeError("Missing diagnostic from ABC")
    missing = run("scratchpad -set abc9.exe missing-fpgaflow-abc9.exe; ")
    if "missing-fpgaflow-abc9.exe" not in missing or "ERROR: ABC:" not in missing:
        raise RuntimeError("Custom ABC executable failure was lost")
    return mapped


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        baseline = exercise(args.original.resolve(strict=True), folder)
        current = exercise(args.candidate.resolve(strict=True), folder)
        if current != baseline:
            raise RuntimeError("ABC9 netlist or sequence of mapping commands changed")
    print("Matched ABC9 netlists, commands, verification, command errors and missing executables")

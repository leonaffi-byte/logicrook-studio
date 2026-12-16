#!/usr/bin/env python3
"""Exercise both product sizes and output-register timing on six Gowin databases."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

TARGETS = (
    "GW1N-9C:GW1N-LV9LQ144C6/I5", "GW2A-18C:GW2A-LV18PG256C8/I7",
    "GW1N-4:GW1N-LV4LQ100C6/I5", "GW1N-9:GW1N-LV9LQ144C6/I5",
    "GW1NSR-4C:GW1NSR-LV4CMG64PC6/I5", "GW2A-18:GW2A-LV18PG256C8/I7",
    "GW2A-18:GW2A-LV18PG256EES",
)


def source(n):
    return f"""module mul(input clk, rst, input [3:0] din, output [3:0] dout);
 reg signed [{n-1}:0] a,b;
 reg signed [{2*n-1}:0] p;
 always @(posedge clk) begin
   a <= {{a[{n-5}:0], din}};
   b <= {{b[{n-5}:0], a[{n-1}:{n-4}]}};
   p <= rst ? 0 : a*b;
 end
 assign dout = p[{n*3//2-1}:{n*3//2-4}] ^ p[{n*3//2+3}:{n*3//2}];
endmodule
"""


def check(out, part, n, objective, packed=None):
    def load(name):
        return json.loads((out / name).read_bytes())

    flow = load("flow.json")
    report = load("route.report.json")
    es = part.endswith("EES")
    if packed is None:
        packed = objective == "minimum-area" and not es
    kind = "MULT9X9" if n == 8 else "MULT18X18"
    cells = load("post_pnr.json")["modules"]["top"]["cells"]
    [(name, product)] = [(k, c) for k, c in cells.items() if c["type"] == kind]
    if (flow["part"] != part or flow["formal"]["state"] != "pass" or flow["check"]["state"] != "pass"
            or (product["parameters"].get("OUT_REG") == "1") != packed
            or (out / "route_input.json").is_file() != packed):
        raise ValueError(f"Unexpected implementation or verification in {out}")
    models = flow.get("unverified_gowin_models", [])
    if es:
        if (flow["timing"]["fmax"] is not None or flow["timing"]["state"] != "not run"
                or flow["verdict"] != "Not fully verified" or report["fmax"]
                or [v["model"] for v in models] != ["A6", "C7/I6", "C8/I7", "C9/I8"]
                or any(v["cells_ns"] < 3 for v in models)):
            raise ValueError(f"Missing model delays or an engineering-sample timing claim in {out}")
        return
    if models or flow["verdict"] != "Verified" or not flow["timing"]["fmax"]:
        raise ValueError(f"No checked timing estimate in {out}")
    # For this stimulus the clock path must include the multiplier itself.
    # Check the per-operand delay including the explicit allowance for OUT_REG.
    gw2 = part.startswith("GW2")
    expected = ((3.884, 3.875) if gw2 else (2.421, 2.420)) if packed else (
        (3.630, 3.640) if gw2 else (0.555, 0.506))
    for path in report["critical_paths"]:
        for step in path["path"]:
            pin = step["from"]["port"]
            if (step["from"]["cell"] == name and re.fullmatch("[AB][0-9]+", pin)
                    and step["type"] == ("setup" if packed else "logic")
                    and (packed or step["to"]["port"].startswith("DOUT"))
                    and abs(step["delay"] - expected[pin.startswith("B")]) <= 0.0011):
                return
    raise ValueError(f"No matching multiplier arc in {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--audit", action="store_true", help="check an existing run")
    args = parser.parse_args()
    for target in TARGETS:
        part = target.split(":")[1]
        for n, objective in [(16, "minimum-area"), (8, "minimum-area"), (16, "performance"), (8, "performance")]:
            folder = args.work / re.sub("[:/]", "_", target) / objective / ("mul" if n == 16 else "small")
            if not args.audit:
                folder.mkdir(parents=True)
                (folder / "mul.v").write_text(source(n), encoding="ascii")
                cmd = [args.cli.resolve(), "build", "mul.v", "--device", target, "--top", "mul", "--freq", "30",
                       "--objective", objective, "--auto-pins", "--seeds", "1", "--rebuild", "-o", "out"]
                with (folder / "build.log").open("xb") as log:
                    result = subprocess.run(cmd, cwd=folder, stdout=log, stderr=subprocess.STDOUT, timeout=180,
                                            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                if result.returncode != (3 if part.endswith("EES") else 0):
                    raise ValueError(f"Unexpected exit code {result.returncode} in {folder}")
            if (folder / "mul.v").read_text(encoding="ascii") != source(n):
                raise ValueError(f"Source mismatch in {folder}")
            check(folder / "out", part, n, objective)
            print(part, n, objective, "OK")


if __name__ == "__main__":
    main()

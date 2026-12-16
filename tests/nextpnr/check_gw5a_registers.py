#!/usr/bin/env python3
"""Compare timed and explicitly untimed GW5A-25A builds on the same pins."""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from benchmark_gowin import EXE, ROOT, TARGETS, digest, short

DIE, PART = TARGETS["gw5a"]
ENV = "FPGAFLOW_GW5A_OUTPUT_REGISTERS"
PARAMS = dict(C_SEL="0", MULT_RESET_MODE="SYNC", OREG_CLK="CLK0",
              OREG_CE="CE0", OREG_RESET="RESET0")
# Expected number of synchronous output registers absorbed by the DSPs.
CASES = [
    ("fir", "minimum-area", 256),
    ("mulsgn", "minimum-area", 32),
    ("mulout", "minimum-area", 16),
    ("mulshared", "minimum-area", 0),
    ("mulsgn", "performance", 0),
    ("mulsgn", "fast-build", 0),
]


def read(path):
    return json.loads(path.read_bytes())


def build(args, folder, case, mode, flag, expected):
    folder.mkdir(parents=True)
    top = "fir" if case == "fir" else "cov"
    design = "fir_ecp5" if case == "fir" else f"cov_{case}_lifcl"
    src = top + ".v"
    shutil.copyfile(ROOT / "designs" / design / src, folder / src)
    tmp = str(short(folder))
    env = dict(os.environ, FPGAFLOW_GOWIN=str(args.suite), FPGAFLOW_GOWIN_PACKER="optimized",
               TEMP=tmp, TMP=tmp, TMPDIR=tmp)
    env[ENV] = flag
    cmd = [args.cli, "build", src, "--top", top, "--device", f"{DIE}:{PART}",
           "--freq", "50", "--seeds", "1", "--objective", mode, "--rebuild", "-o", "out"]
    if flag == "off":
        cmd.append("--auto-pins")
    else:
        cmd.extend(["--constraints", folder.parent / "off/out/pins.cst"])
    with (folder / "build.log").open("xb") as stream:
        result = subprocess.run(cmd, cwd=folder, env=env, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=300)
    (folder / "exit.txt").write_text(str(result.returncode), encoding="ascii")
    if result.returncode != (3 if expected else 0):
        raise ValueError(f"Unexpected CLI exit in {folder}")


def repack(args, folder, die=DIE, kind="MULTALU27X18"):
    """Change only the output register parameters on an otherwise identical route."""
    post = folder / "out/post_pnr.json"
    data = read(post)
    for c in data["modules"]["top"]["cells"].values():
        if c["type"] == kind:
            c["parameters"] = {"C_SEL": "0"} if kind == "MULTALU27X18" else {}
    control = folder / "bypass.json"
    control.write_text(json.dumps(data), encoding="ascii")
    tools = args.suite / "bin"
    lib = args.suite / "lib"
    python = lib / ("python3" + EXE)
    launch = [tools / "gowin_pack"]
    if EXE:
        launch = [python, tools / "gowin_pack-script.py"]
    env = dict(os.environ, PATH=os.pathsep.join([str(tools), str(lib), os.environ["PATH"]]),
               YOSYSHQ_ROOT=str(args.suite), PYTHON_EXECUTABLE=str(python),
               PYTHONDONTWRITEBYTECODE="1")
    for name, src in [("stock", post), ("bypass", control)]:
        with (folder / (name + ".log")).open("xb") as stream:
            subprocess.run([*launch, "-d", die, "-o", name + ".fs", src], check=True,
                           cwd=folder, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=300)


def check(folder, case, mode, flag, moved):
    out = folder / "out"
    flow = read(out / "flow.json")
    report = read(out / "route.report.json")
    post = read(out / "post_pnr.json")["modules"]["top"]
    settings = post["settings"]
    timing = flow["timing"]
    image = digest(out / "design.fs")
    expected_exit = 3 if moved else 0
    if (int((folder / "exit.txt").read_text()) != expected_exit
            or flow["build"] != "ok" or flow["sha256"] != image or flow["part"] != PART
            or any(flow[k] for k in ("reused", "synthesis_reused", "implementation_reused"))
            or flow["check"]["state"] != "pass" or flow["formal"]["state"] != "pass"
            or settings["packer.speed"] != "C2/I1" or settings["packer.partno"] != PART
            or "packer.untimed" in settings or "Hold/min time violation" in (out / "best.log").read_text()):
        raise ValueError(f"Invalid build or failed equivalence in {folder}")
    [seed] = flow["seeds"]
    metrics = {k.lower(): report["utilization"][k]["used"] for k in ("LUT4", "DFF", "ALU")}
    products = [c for c in post["cells"].values() if c["type"] == "MULTALU27X18"]
    if len(products) != (8 if case == "fir" else 1):
        raise ValueError(f"Unexpected multiplier count in {folder}")
    if moved:
        if (timing["state"] != "not run" or timing["fmax"] is not None or seed["mhz"] is not None
                or report["fmax"] or report["critical_paths"] or flow["verdict"] != "Not fully verified"
                or flow["placement_input"] != "route_input.json"
                or int(settings["packer.untimed_oreg"], 2) != 1 or int(settings["timing_driven"], 2)
                or not any(f"moved {moved} synchronous" in s for s in flow["notes"])
                or any(c["parameters"] != PARAMS for c in products)):
            raise ValueError(f"Unexpected timing or register selection in {folder}")
        control = read(folder / "bypass.json")["modules"]["top"]
        for cell in post["cells"].values():
            if cell["type"] == "MULTALU27X18":
                cell["parameters"] = {"C_SEL": "0"}
        if control != post or digest(folder / "stock.fs") != image or digest(folder / "bypass.fs") == image:
            raise ValueError(f"Stock packing or bypass control failed in {folder}")
    elif (flow["verdict"] != "Verified" or timing["state"] != "met" or not timing["fmax"]
          or seed["mhz"] != timing["fmax"] or not report["fmax"] or "packer.untimed_oreg" in settings
          or any("OREG_CLK" in c["parameters"] for c in products)):
        raise ValueError(f"Missing normal timing in {folder}")
    return dict(design=case, objective=mode, request=flag, part=PART,
                timing=timing["state"], mhz=(timing["fmax"] if case != "mulout" else None) or "",
                **metrics, dsp=len(products), moved=moved, simulation="pass", formal="pass",
                stock_match="yes" if moved else "", bypass_changed="yes" if moved else "",
                image=image, synth=digest(out / "synth.json"), cst=digest(out / "pins.cst"))


def compare(base, trial, moved):
    for key in ("synth", "cst", "alu", "dsp"):
        if base[key] != trial[key]:
            raise ValueError(f"{key} differs on {base['design']}")
    for key in ("dff", "lut4"):
        if base[key] - trial[key] != moved:
            raise ValueError(f"Incorrect {key} difference on {base['design']}")
    if not moved and (base["image"], base["mhz"]) != (trial["image"], trial["mhz"]):
        raise ValueError(f"Changed an ineligible build on {base['design']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["cli", "suite", "work"]:
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    rows = []
    for case, mode, moved in CASES:
        for flag in ("off", "untimed"):
            folder = args.work / mode / case / flag
            expected = moved if flag == "untimed" else 0
            if not args.audit:
                build(args, folder, case, mode, flag, expected)
                if expected:
                    repack(args, folder)
            rows.append(check(folder, case, mode, flag, expected))
        compare(*rows[-2:], moved)
        print(case, mode, "passed", flush=True)
    output = args.work / "results.csv"
    if args.audit:
        expected = list(csv.DictReader(output.read_text().splitlines()))
        if expected != [{k: str(v) for k, v in row.items()} for row in rows]:
            raise ValueError("Build evidence differs from the saved results")
    else:
        with output.open("x", newline="", encoding="ascii") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()

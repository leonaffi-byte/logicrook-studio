#!/usr/bin/env python3
"""Offline sensitivity study. No grade assignments, product timing verdicts or bitstreams."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

from build_gowin_router import BINARY, ROOT, build

PATCH = ROOT / "patches/nextpnr-gowin/study-post-route-timing.patch"
MODELS = {"GW1NZ-1": ("8", "9", "10", "11"), "GW2A-18": ("A6", "C7/I6", "C8/I7", "C9/I8")}


def load_cases(folder, untimed):
    """Read counter builds from check_gowin.py --objective minimum-area."""
    selected = {}
    for path in sorted(folder.glob("*/out/flow.json")):
        info = json.loads(path.read_bytes())
        die, part = info["device"], info["part"]
        if die not in MODELS:
            continue
        out = path.parent
        if (info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"
                or info["sha256"] != hashlib.sha256((out / "design.fs").read_bytes()).hexdigest()
                or info["selected_seed"] != 1 or info["build"] != "ok"
                or (info["timing"]["state"] == "not run") != untimed):
            raise ValueError(f"Unexpected build at {out}")
        if untimed:
            if info["timing"]["fmax"] is not None or "untimed" not in info["seeds"][0]["routing"]:
                raise ValueError(f"Unexpected grade at {out}")
            key = (die, part)
        else:
            # Take one characterized control per grade on each of these dies.
            speed = next((g for g in ("C5/I4", "C6/I5", "A6", "C7/I6", "C8/I7", "C9/I8") if part.endswith(g)), None)
            if not speed:
                continue
            key = (die, speed)
        selected.setdefault(key, (out, info))
    if untimed:
        with (ROOT / "results/gowin/untimed_area.csv").open(encoding="utf8") as f:
            expected = {(r["device"], r["part"]) for r in csv.DictReader(f)}
    else:
        expected = {("GW1NZ-1", g) for g in ("C5/I4", "C6/I5")} | {("GW2A-18", g) for g in MODELS["GW2A-18"]}
    if set(selected) != expected:
        raise ValueError(f"Expected the complete counter sweep at {folder}")
    return selected.values()


def replay(exe, work, suite, out, info, model):
    die, part = info["device"], info["part"]
    graph = suite / "share/nextpnr/himbaechel/gowin" / f"chipdb-{die}.bin"
    control = model == "control"
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        dest = Path(scratch)
        cmd = [exe, "--chipdb", graph, "--device", part, "--vopt", "family=" + die,
               "--json", out / "synth.json", "--vopt", "cst=" + str(out / "pins.cst"), "--seed", "1",
               "--timing-allow-fail", "--report", "report.json", "--write", "route.json"]
        cmd += ["--freq", "100"] if control else ["--vopt", "untimed", "--no-tmdriv"]
        proc = subprocess.run(cmd, cwd=dest, env=dict(os.environ, FPGAFLOW_GOWIN_PROBE=model),
                              timeout=180, capture_output=True)
        if proc.returncode:
            raise ValueError(f"{part} {model}: {proc.stderr.decode(errors='replace')[-600:]}")
        original = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]
        actual = json.loads((dest / "route.json").read_bytes())["modules"]["top"]
        for design in (original, actual):
            settings = design.pop("settings")
            if (settings["packer.partno"], settings["packer.chipdb"]) != (part, die):
                raise ValueError("Part mismatch")
        if original != actual:
            raise ValueError(f"Physical design changed for {part} with {model}")
        report = json.loads((dest / "report.json").read_bytes())
        before = json.loads((out / "route.report.json").read_bytes())
        if report["utilization"] != before["utilization"] or not report["critical_paths"]:
            raise ValueError(f"Changed resources or empty paths for {part}")
        if control and any(before[k] != report[k] for k in ("critical_paths", "fmax")):
            raise ValueError(f"Known timing did not reproduce for {part}")
        [clock] = report["fmax"].values()
        mhz = clock["achieved"]
        if not math.isfinite(mhz) or mhz <= 0:
            raise ValueError("Invalid path delay")
        # The router has no valid target for these hypothetical tables.
        # Deliberately discard the default constraint and any pass/fail text.
        return dict(part=part, package=info["package"], model=model,
                    status="control" if control else "unverified model",
                    model_mhz=round(mhz, 3), counter_image_sha256=info["sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("timed", "untimed", "suite", "output"):
        parser.add_argument("--" + name, type=lambda x: Path(x).resolve(), required=True)
    for name in ("nextpnr", "mimalloc", "work"):
        parser.add_argument("--" + name, type=lambda x: Path(x).resolve())
    parser.add_argument("--jobs", type=int, default=4)
    parser.set_defaults(area=True)
    args = parser.parse_args()
    if args.jobs <= 0 or args.output.exists():
        parser.error("Choose a new output CSV and a positive job count")
    controls = load_cases(args.timed, False)
    cases = load_cases(args.untimed, True)
    with tempfile.TemporaryDirectory(dir=args.work, prefix="gw-study-") as temp:
        work = Path(temp)
        os.environ.update(TEMP=temp, TMP=temp, TMPDIR=temp)
        # The study executable and intermediate reports stay in this private
        # directory. No changes to either production router or the input runs.
        exe = build(args, work, extra_patches=[PATCH]) / BINARY
        rows = [replay(exe, work, args.suite, out, info, "control") for out, info in controls]
        for out, info in cases:
            trials = [replay(exe, work, args.suite, out, info, model) for model in MODELS[info["device"]]]
            # Earlier routers only write the untimed design. New ones run a
            # single comparison pass. Check it against four isolated processes.
            if "unverified_gowin_models" in info:
                observed = [(r["model"], round(r["model_mhz"], 3)) for r in info["unverified_gowin_models"]]
                if observed != [(r["model"], r["model_mhz"]) for r in trials]:
                    raise ValueError(f"Integrated and offline models differ for {info['part']}")
            rows.extend(trials)
        with args.output.open("x", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print("Six controls matched. The other 36 rows are hypothetical, not device timing ratings.")


if __name__ == "__main__":
    main()

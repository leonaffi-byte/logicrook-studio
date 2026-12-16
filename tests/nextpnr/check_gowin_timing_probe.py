#!/usr/bin/env python3
"""Prepare board-free Gowin timing probes and optionally check LogicRook builds."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from check_gowin import ROOT, cases, readback

CONTROLS = {"GW1NZ-1": "GW1NZ-LV1QN48C6/I5", "GW2A-18": "GW2A-LV18PG256EC8/I7"}
MODELS = {"GW1NZ-1": ["8", "9", "10", "11"], "GW2A-18": ["A6", "C7/I6", "C8/I7", "C9/I8"]}
PORTS = ("clk", "rst", "din", "dout")
SOURCE = Path(__file__).with_name("timing_probe.v")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reference_script(part):
    """Run with gw_sh from inside one probe directory. No programming commands."""
    if not re.fullmatch(r"[A-Z0-9-]+(?:/I[0-9]+)?", part):
        raise ValueError("Unexpected order code")
    return (f"set_device {{{part}}}\n"
            "add_file timing_probe.v\n"
            "add_file pins.cst\n"
            "add_file clock.sdc\n"
            "set_option -synthesis_tool GowinSynthesis\n"
            "set_option -top_module timing_probe\n"
            "run all\n")


def collect_reference(jobs, apycula, *, gw_sh=None, reports=None):
    """Compare independent reports, preserving partial results and every failed control."""
    from compare_gowin_report import diagnose

    controls = {}
    for folder, job in jobs:
        part, die = job["part"], job["device"]
        control = part == CONTROLS[die]
        row = dict(part=part, device=die, control=control)
        try:
            if gw_sh:
                with (folder / "reference.log").open("xb") as log:
                    subprocess.run([gw_sh, "reference.tcl"], cwd=folder, check=True, timeout=600,
                                   stdout=log, stderr=subprocess.STDOUT)
            source = reports / folder.name if reports else folder
            files = list(source.rglob("*_tr_content.html"))
            if len(files) != 1:
                raise ValueError(f"Expected one detailed timing report, found {len(files)}")
            result = diagnose(files[0].read_bytes(), part, apycula)
            if result["device"] != die:
                raise ValueError("Unexpected device revision")
            (folder / "comparison.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
            best = result["comparisons"][0]
            wires = best["short_routes"]
            row.update(version=result["version"], sha256=result["sha256"], model=best["model"],
                       scale=best["scale"], matches=best["matches"], samples=result["distinct_samples"],
                       short_compatible=wires["compatible"], short_unexplained=wires["unexplained"])
            if result["diagnostic"] != "unique cell match":
                row["status"] = "inconclusive cells"
            elif control:
                if best["model"] != result["printed_grade"]:
                    raise ValueError("Control matched a different speed table")
                controls[die] = result["version"]
                row["status"] = "control matched"
            elif controls.get(die) != result["version"]:
                row["status"] = "missing matching control version"
            else:
                row["status"] = "review cell hypothesis"
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            row.update(status="error", error=str(exc))
        yield row


def prepare(work):
    """Use the same four trial pads for a package across speed grades."""
    pins = {}
    with (ROOT / "results/gowin/untimed_serial.csv").open(encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            key = row["device"], row["package"]
            locs = {p: row[p] for p in PORTS}
            if pins.setdefault(key, locs) != locs:
                raise ValueError(f"Inconsistent trial pads for {key}")
    controls = [(part, die, pads) for part, die, pads in cases()
                if part["part"] == CONTROLS.get(part["device"])]
    jobs = list(cases(untimed=True))
    if len(controls) != 2 or len(jobs) != 9:
        raise ValueError("Expected two known grades and nine untimed parts")
    work.mkdir(parents=True)
    for target, die, pads in controls + jobs:
        code = target["part"]
        locs = pins[die, target["package"]]
        if (len(set(locs.values())) != 4 or not set(locs.values()) <= pads.keys()
                or "GCLK" not in pads[locs["clk"]]["functions"]):
            raise ValueError(f"Invalid trial pads for {code}")
        folder = work / code.replace("/", "_")
        folder.mkdir()
        shutil.copyfile(SOURCE, folder / SOURCE.name)
        cst = "".join(f'IO_LOC "{k}" {v};\nIO_PORT "{k}" IO_TYPE=LVCMOS33;\n' for k, v in locs.items())
        (folder / "pins.cst").write_bytes(cst.encode("ascii"))
        (folder / "clock.sdc").write_bytes(b"create_clock -name clk -period 20 [get_ports {clk}]\n")
        job = dict(device=die, part=code, package=target["package"], build=target["build"], **locs)
        (folder / "target.json").write_text(json.dumps(job, indent=2) + "\n", encoding="utf8")
        (folder / "reference.tcl").write_bytes(reference_script(code).encode("ascii"))
        yield folder, job


def check(cli, folder, job, objective):
    untimed = job["build"] == "untimed"
    device, part = job["device"], job["part"]
    cmd = [cli, "build", SOURCE.name, "pins.cst", "--top", "timing_probe",
           "--device", f"{device}:{part}", "--seeds", "1", "--freq", "50",
           "--objective", objective, "--rebuild", "-o", "out"]
    env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
    with (folder / "build.log").open("xb") as log:
        proc = subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    if proc.returncode != (3 if untimed else 0):
        raise ValueError(f"Unexpected build status for {part}, see {folder / 'build.log'}")
    out = folder / "out"
    info = json.loads((out / "flow.json").read_bytes())
    timing = info["timing"]
    route = json.loads((out / "route.report.json").read_bytes())
    design = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]
    settings = design["settings"]
    pins = re.findall(r'^IO_LOC "([^"]+)" ([A-Z0-9]+);$', (out / "pins.cst").read_text(), re.M)
    used = {k: v["used"] for k, v in route["utilization"].items()}
    if (info["build"] != "ok" or any(info[k] != job[k] for k in ("device", "part", "package"))
            or (settings["packer.partno"], settings["packer.chipdb"]) != (part, device)
            or bool(int(settings.get("packer.untimed", "0"), 2)) != untimed
            or len(pins) != 4 or dict(pins) != {k: job[k] for k in PORTS}
            or used["IOB"] != 4 or used["DFF"] != 48 or not used["ALU"] or not used["LUT4"]
            or "/SPINE" not in design["netnames"]["clk_IBUF_I_O"]["attributes"]["ROUTING"]
            or info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"
            or any(info[k] for k in ("reused", "synthesis_reused", "implementation_reused", "verification_reused"))
            or digest(out / "design.fs") != info["sha256"]):
        raise ValueError(f"Design or verification mismatch for {part}")
    models = info.get("unverified_gowin_models", [])
    if objective == "fast-build" and not any(n.startswith("Gowin Fast build") for n in info["notes"]):
        raise ValueError(f"Missing Fast build selection for {part}")
    if untimed:
        if (timing["fmax"] is not None or timing["state"] != "not run"
                or info["verdict"] != "Not fully verified" or route["fmax"] or route["critical_paths"]
                or any(seed["mhz"] is not None for seed in info["seeds"])
                or "frame CRCs" not in "\n".join(info["notes"])
                or [m["model"] for m in models] != MODELS[device]
                or any(not math.isfinite(m[key]) or m[key] <= 0 for m in models
                       for key in ("model_mhz", "path_ns", "cells_ns", "routing_ns"))):
            raise ValueError(f"Expected four separate hypotheses and no timing verdict for {part}")
        text = (folder / "build.log").read_text(encoding="utf8", errors="replace")
        for model in models:
            if "critical_path" in model:
                check_path_connections(model["critical_path"], design)
            if "checks" in model:
                check_margins(model, design, text, timing["targets"]["clock"])
        # A numeric model ID alone does not identify the operating corner of a part.
        expected = {
            "I2": {"10": "I2 typical"},
            "I3": {"8": "I3 slow", "11": "I3 typical"},
            "ES": {"C7/I6": "ES alias"},
        }[part[-2:]]
        labels = {m["model"]: m["hypothesis"] for m in models if "hypothesis" in m}
        if (labels != expected or "None sets a safe clock" not in text
                or any(label not in text for label in expected.values())):
            raise ValueError(f"Incorrect timing hypotheses for {part}")
    elif (timing["state"] != "met" or not timing["fmax"] or not route["critical_paths"]
          or info["verdict"] != "Verified" or models):
        raise ValueError(f"Known grade did not pass timing for {part}")
    return dict(**job, lut4=used["LUT4"], ff=used["DFF"], alu=used["ALU"],
                simulation=info["check"]["state"], formal=info["formal"]["state"],
                timing=timing["state"], mhz=timing["fmax"], hypotheses=len(models),
                image_sha256=info["sha256"]), models


def check_margins(model, design, text, target_mhz):
    """The four-pin probe uses only rising edges. Check raw delays and the CLI separately."""
    checks = model["checks"]
    full = checks["full_cycle_ns"]
    hold = checks["hold_slack_ns"]
    endpoint = checks["hold_endpoint"]
    cell, _, pin = endpoint.rpartition(".")
    ports = design["cells"].get(cell, {}).get("connections", {})
    if ("half_cycle_ns" in checks or not math.isfinite(full) or not math.isfinite(hold)
            or not math.isclose(full, 1000 / model["model_mhz"], abs_tol=0.00001, rel_tol=1e-6)
            or not math.isclose(full, model["path_ns"], abs_tol=0.00001, rel_tol=1e-6)
            or pin not in ports or target_mhz != 50):
        raise ValueError(f"Invalid register timing for {model['model']}")
    slack = 1000 / target_mhz - full
    expected = [model["model"], f"{slack:+.3f}", f"{hold:+.3f}", endpoint]
    if not any(line.split() == expected for line in text.splitlines()):
        raise ValueError(f"CLI slack mismatch for {model['model']}")


def check_path_connections(path, design):
    """Match both endpoints of every routed step to the saved scalar net."""
    if path["clock"] not in design["netnames"]:
        raise ValueError("Unknown path clock")
    for step in path["steps"]:
        for side in ("from", "to"):
            cell, _, pin = step[side].rpartition(".")
            ports = design["cells"].get(cell, {}).get("connections", {})
            if pin not in ports:
                raise ValueError(f"Unknown path endpoint {step[side]}")
            if step["kind"] == "routing":
                bits = design["netnames"].get(step.get("net"), {}).get("bits")
                if not bits or ports[pin] != bits:
                    raise ValueError(f"Wrong net at {step[side]}")


def path_summary(row, model, path):
    """Cross-check the optional critical path independently of the CLI parser."""
    steps = path["steps"]
    if not path["clock"] or not steps or any(not step["from"] or not step["to"]
                                             or not math.isfinite(step["delay_ns"])
                                             or (step["kind"] == "routing" and not step.get("net"))
                                             for step in steps):
        raise ValueError(f"Incomplete critical path for {row['part']}")
    for key, kinds in (("path_ns", None), ("cells_ns", {"setup", "clk-to-q", "logic"}),
                       ("routing_ns", {"routing"})):
        total = math.fsum(step["delay_ns"] for step in steps if kinds is None or step["kind"] in kinds)
        if abs(total - model[key]) > (len(steps) + 1) * 0.00000051:
            raise ValueError(f"Inconsistent {key} for {row['part']}")
    longest = max(steps, key=lambda step: step["delay_ns"])
    return dict(part=row["part"], model=model["model"], status="unverified", clock=path["clock"],
                steps=len(steps), kind=longest["kind"], delay_ns=longest["delay_ns"],
                source=longest["from"], destination=longest["to"], net=longest.get("net", ""),
                image_sha256=row["image_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="New directory for the 11 sets of inputs")
    parser.add_argument("--cli", type=Path, help="Also build and verify with the LogicRook CLI")
    parser.add_argument("--objective", choices=("performance", "minimum-area", "fast-build"), default="performance")
    parser.add_argument("--readback", type=Path, help="Also decode images with the accelerated gowin-pack directory")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--gw-sh", type=Path, help="Optional local Gowin Tcl executable for reference runs")
    source.add_argument("--reports", type=Path, help="Inspect a separate tree of existing per-part HTML reports")
    parser.add_argument("--apycula", type=Path, help="Directory of pinned Apicula databases for reference checks")
    parser.add_argument("--require-paths", action="store_true", help="Require critical paths for all model rows")
    parser.add_argument("--require-margins", action="store_true", help="Require setup and hold checks on all models")
    args = parser.parse_args()
    if args.require_margins and not args.cli:
        parser.error("--require-margins needs --cli")
    if args.require_paths and not args.cli:
        parser.error("--require-paths needs --cli")
    if args.gw_sh or args.reports:
        if not args.apycula or not args.apycula.is_dir():
            parser.error("Reference checks require --apycula with the pinned databases")
        if args.gw_sh:
            if not args.gw_sh.is_file():
                parser.error("Pass the installed executable path to --gw-sh")
            args.gw_sh = args.gw_sh.resolve()
        if args.reports and not args.reports.is_dir():
            parser.error("Expected a directory of saved reports")
        sys.path.insert(0, str(ROOT / "scripts"))
    elif args.apycula:
        parser.error("--apycula requires --gw-sh or --reports")
    if args.readback:
        if not args.cli or not __debug__ or not (args.readback / "apycula/bslib.py").is_file():
            parser.error("Use --cli and a gowin-pack directory with Python assertions enabled")
        sys.path.insert(0, str(args.readback.resolve()))
        targets = {(p["device"], p["part"]): p for untimed in (False, True) for p, _, _ in cases(untimed)}
    if args.work.exists():
        parser.error("Choose a new work directory")
    jobs = list(prepare(args.work.resolve()))
    print(f"Prepared {len(jobs)} trials. Do not program images built with these trial pins.")
    if args.cli:
        comparisons = []
        paths = []
        margins = []
        with (args.work / "checks.csv").open("x", newline="", encoding="utf8") as stream:
            writer = None
            for folder, job in jobs:
                row, models = check(args.cli.resolve(), folder, job, args.objective)
                if args.readback:
                    readback(folder / "out", targets[job["device"], job["part"]], job["device"])
                if writer is None:
                    writer = csv.DictWriter(stream, list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                print(row["part"], row["timing"], row["hypotheses"], "hypotheses")
                for model in models:
                    checks = model.pop("checks", None)
                    if checks is not None:
                        margins.append(dict(part=row["part"], model=model["model"], status="unverified",
                                            target_mhz=50, setup_slack_ns=round(20 - checks["full_cycle_ns"], 6),
                                            **checks, image_sha256=row["image_sha256"]))
                    elif args.require_margins:
                        raise ValueError(f"Missing setup and hold checks for {row['part']}")
                    path = model.pop("critical_path", None)
                    if path is not None:
                        paths.append(path_summary(row, model, path))
                    elif args.require_paths:
                        raise ValueError(f"Missing critical path for {row['part']}")
                    comparisons.append(dict(part=row["part"], objective=args.objective, status="unverified",
                                            image_sha256=row["image_sha256"], **model))
        fields = ("part", "objective", "status", "model", "hypothesis", "model_mhz",
                  "path_ns", "cells_ns", "routing_ns", "image_sha256")
        with (args.work / "models.csv").open("x", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(comparisons)
        if margins:
            with (args.work / "margins.csv").open("x", newline="", encoding="utf8") as stream:
                writer = csv.DictWriter(stream, list(margins[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(margins)
        if paths:
            with (args.work / "paths.csv").open("x", newline="", encoding="utf8") as stream:
                writer = csv.DictWriter(stream, list(paths[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(paths)
    if args.gw_sh or args.reports:
        fields = ("part", "device", "control", "status", "version", "sha256", "model", "scale",
                  "matches", "samples", "short_compatible", "short_unexplained", "error")
        incomplete = False
        with (args.work / "reference.csv").open("x", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fields, lineterminator="\n")
            writer.writeheader()
            for row in collect_reference(jobs, args.apycula, gw_sh=args.gw_sh, reports=args.reports):
                writer.writerow(row)
                stream.flush()
                print(row["part"], row["status"], row.get("error", ""), flush=True)
                incomplete |= row["status"] not in ("control matched", "review cell hypothesis")
        print("Diagnostic comparisons only. No speed grades or clock limits assigned.")
        if incomplete:
            raise SystemExit(3)


if __name__ == "__main__":
    main()

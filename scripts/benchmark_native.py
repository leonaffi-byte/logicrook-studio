#!/usr/bin/env python3
"""Measure native build latency and verify the results of every timed run."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = ["acc8_hx1k", "crc8_hx1k", "acc8_lifcl", "acc8_xo2", "acc8_ecp5", "uart_xo2", "fir_ecp5"]


def measure(exe, project, dest, mode, env, options=()):
    dest.mkdir(exist_ok=mode == "repeat")
    command = [exe, "build", project, "-o", dest, *options]
    if mode in ("fresh", "fast-control"):
        command.append("--rebuild")
    with (dest / "build.log").open("wb") as log:
        start = time.perf_counter()
        ret = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        seconds = time.perf_counter() - start
    report_path = dest / "flow.json"
    report = json.loads(report_path.read_bytes()) if report_path.exists() else {}
    if report.get("bitstream"):
        bitstream = dest / Path(report["bitstream"]).name
        if hashlib.sha256(bitstream.read_bytes()).hexdigest() != report["sha256"]:
            raise RuntimeError(f"Incorrect bitstream checksum in {dest}")
    if mode != "baseline":
        # A smaller budget can remove the only seed meeting the clock.
        # Compare that failure to a forced run, with both checks still required.
        missed = (mode in ("smaller", "fast-control") and ret.returncode == 1
                  and report.get("verdict") == "Failed" and report["timing"]["state"] == "missed"
                  and not report["reused"])
        met = (ret.returncode == 0 and report.get("verdict") == "Verified"
               and report["timing"]["state"] == "met")
        if (not (met or missed) or not report.get("bitstream")
                or report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"):
            raise RuntimeError(f"Unverified result in {dest}")
        if mode == "smaller":
            if report["reused"] == report.get("synthesis_reused", False):
                raise RuntimeError(f"Expected either a verified restore or new routing in {dest}")
        else:
            if report["reused"] != (mode == "repeat"):
                raise RuntimeError(f"Unexpected cache state in {dest}")
            if report.get("synthesis_reused", False) != (mode in ("retune", "expanded")):
                raise RuntimeError(f"Unexpected synthesis cache state in {dest}")
        if "configuration held at zero" in report["check"]["line"] and not (dest / "check_stable.log").is_file():
            raise RuntimeError(f"Missing supplemental simulation log in {dest}")
    return seconds, report


def bitwise_testbench(work):
    """Replay the scalar reference loop even when both binaries can compare buses."""
    tb = (work / "check_tb.v").read_text(encoding="utf-8")
    # The native monitor only reports that enough unknown samples have
    # accumulated to start a second simulation. Accept exactly the expected
    # threshold and side-effect-free notification when comparing older builds.
    widths = re.findall(r"^  wire \[(\d+):0\] __rtl_(\w+), __gate_\2;", tb, re.M)
    cycles = re.search(r"__cyc < (\d+);", tb)
    start = re.search(r"if \(__cyc >= (\d+)\) begin", tb)
    if widths and cycles and start:
        samples = (int(cycles[1]) - int(start[1])) * sum(int(msb) + 1 for msb, _ in widths)
        notice = ("  initial begin\n"
                  f"    wait (__unknown >= {(samples + 3) // 4} && __compared > 0 && __errs == 0);\n"
                  '    $display("FPGAFLOW CHECK: configuration replay needed");\n'
                  "    $fflush();\n  end\n")
        tb = tb.replace(notice, "", 1)
    for msb, name in widths:
        width = int(msb) + 1
        if width > 1:
            fast = (f"        if (__rtl_{name} == __gate_{name}) __compared = __compared + {width};\n"
                    "        else\n")
            loop = f"        for (__b = 0; __b < {width}; __b = __b + 1) begin\n          if (__rtl_{name}[__b]"
            tb = tb.replace(fast + loop, loop)
    return tb


def simulation_counts(work):
    """Retain exact counts, including unknowns hidden by rounded report percentages."""
    counts = {}
    for name in ("check.log", "check_stable.log"):
        path = work / name
        if name == "check_stable.log" and not path.exists():
            continue
        lines = [line for line in path.read_bytes().splitlines() if line.startswith(b"CHECK RESULT ")]
        if len(lines) != 1 or not re.fullmatch(
                rb"CHECK RESULT cycles=\d+ compared=\d+ unknown=\d+ mismatches=0", lines[0]):
            raise RuntimeError(f"Expected one successful comparison in {path}")
        counts[name] = lines[0]
    return counts


def compare_gate_models(folder, previous, fresh):
    """Drive both automatic gate comparators with the same four-state testbench."""
    if previous.get("verdict") != "Verified" or previous.get("sha256") != fresh["sha256"]:
        raise RuntimeError("Gate comparison needs two verified builds of the same bitstream")
    return _replay_gate_models(folder, previous, fresh)


def _replay_gate_models(folder, previous, fresh):
    """Compare every output bit after the caller has validated the two builds."""
    old, new = (Path(r["bitstream"]).parent for r in (previous, fresh))
    work = folder / "gate-comparison"
    work.mkdir()
    tb = bitwise_testbench(new)
    if tb != bitwise_testbench(old):
        raise RuntimeError("Different generated stimuli or comparison logic")
    gate = re.search(r"^  (__gate_\w+) u_gate \(", tb, re.M)
    widths = re.findall(r"^  wire \[(\d+):0\] __rtl_(\w+), __gate_\2;", tb, re.M)
    cycles = re.search(r"__cyc < (\d+);", tb)
    if not gate or not widths or not cycles or int(cycles[1]) == 0:
        raise RuntimeError("Unsupported comparison testbench")
    expected = int(cycles[1]) * sum(int(msb) + 1 for msb, _ in widths)

    # Use the reference gate in place of the RTL, including warm-up cycles
    # and unknowns. The existing !== comparison distinguishes X from Z.
    tb, refs = re.subn(r"^  \w+ u_rtl \(", "  __reference_gate u_rtl (", tb, flags=re.M)
    tb, warmup = re.subn(r"if \(__cyc >= \d+\)", "if (1)", tb)
    tb, unknown = re.subn(r"if \(__rtl_\w+\[__b\] === 1'bx .*?\) __unknown", "if (0) __unknown", tb)
    reference, renamed = re.subn(r"^module " + re.escape(gate[1]) + r"\(",
                                  "module __reference_gate(",
                                  (old / "gate_check.v").read_text(encoding="utf-8"), flags=re.M)
    if (refs, warmup, unknown, renamed) != (1, 1, len(widths), 1):
        raise RuntimeError("Cannot compare every gate output")
    (work / "tb.v").write_text(tb, encoding="utf-8")
    (work / "reference.v").write_text(reference, encoding="utf-8")
    tools = Path(os.environ.get("FPGAFLOW_TOOLCHAIN", ROOT / "toolchain")) / "bin"
    path = os.pathsep.join((str(tools.resolve()), os.environ.get("PATH", "")))
    iv, vvp = (shutil.which(exe, path=path) for exe in ("iverilog", "vvp"))
    if not iv or not vvp:
        raise RuntimeError("Icarus is required to compare gate models")
    cmd = [iv, "-g2012", "-DNO_INCLUDES", "-s", "__check_tb", "-o", "compare.vvp"]
    # Match the native compiler's primitive models. SB_MAC16 is a search
    # library so that an existing implementation is never shadowed.
    mac = ".ice40_models/SB_MAC16.v"
    for lib in (mac, "nexus_ebr.v", "ecp5_ebr.v", "ecp5_mult.v", "ecp5_dsp.v", "machxo_prims.v", "machxo_ebr.v"):
        if not (new / lib).is_file() and not (old / lib).is_file():
            continue
        if (not (new / lib).is_file() or not (old / lib).is_file()
                or (new / lib).read_bytes() != (old / lib).read_bytes()):
            raise RuntimeError(f"Different primitive libraries for {lib}")
        cmd.extend(["-y", (new / lib).parent] if lib == mac else ["-l", new / lib])
    env = dict(os.environ, PATH=path)
    with (work / "compile.log").open("wb") as log:
        subprocess.run([*cmd, new / "gate_check.v", "reference.v", "tb.v"], cwd=work, env=env,
                       check=True, timeout=600, stdout=log, stderr=subprocess.STDOUT)
    runs = {"random": []}
    if (new / "check_stable.log").is_file() or (old / "check_stable.log").is_file():
        runs["stable"] = ["+FPGAFLOW_STABLE_CONFIG"]
    for name, flags in runs.items():
        output = subprocess.check_output([vvp, "-n", "compare.vvp", *flags], cwd=work, env=env,
                                         timeout=600, stderr=subprocess.STDOUT)
        (work / f"{name}.log").write_bytes(output)
        target = f"CHECK RESULT cycles={cycles[1]} compared={expected} unknown=0 mismatches=0"
        if output.splitlines().count(target.encode()) != 1:
            raise RuntimeError(f"Gate comparison failed in {work / (name + '.log')}")
    return expected * len(runs)


def compare_routes(first, second, design):
    for key in ("device", "part", "package", "sha256", "timing", "utilization", "check", "formal", "verdict"):
        if first[key] != second[key]:
            raise RuntimeError(f"{key} differs from the forced build for {design}")

    if first.get("selected_seed") != second.get("selected_seed"):
        raise RuntimeError(f"selected_seed differs from the forced build for {design}")

    def without_duration(report):
        return [{k: v for k, v in row.items() if k != "seconds"} for row in report["seeds"]]

    if without_duration(first) != without_duration(second):
        raise RuntimeError(f"Seed results differ from the forced build for {design}")


def compare_route_quality(previous, fresh, design, *, allow_existing_miss=False, allow_profile_changes=False):
    """Require functional checks, comparable trials and a non-regressing winning clock."""
    for key in ("device", "part", "package", "utilization"):
        if previous[key] != fresh[key]:
            raise RuntimeError(f"{key} changed for {design}")
    for key in ("source", "targets"):
        if previous["timing"][key] != fresh["timing"][key]:
            raise RuntimeError(f"Timing {key} changed for {design}")

    def trials(report):
        met = report["verdict"] == "Verified" and report["timing"]["state"] == "met"
        missed = (allow_existing_miss and previous["timing"]["state"] == "missed"
                  and report["verdict"] == "Failed" and report["timing"]["state"] == "missed")
        if (not (met or missed) or report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"):
            raise RuntimeError(f"Unverified route for {design}")
        rows = report["seeds"]
        if not rows or any(row["seed"] != n or row["rc"] != "0"
                           or row["mhz"] is None or not math.isfinite(row["mhz"]) or row["mhz"] <= 0
                           for n, row in enumerate(rows, start=1)):
            raise RuntimeError(f"Incomplete seed measurements for {design}")
        best = max(rows, key=lambda row: row["mhz"])
        if best["seed"] != report["selected_seed"] or best["mhz"] != report["timing"]["fmax"]:
            raise RuntimeError(f"Incorrect winner for {design}")
        return [row["routing"] for row in rows]

    first, second = trials(previous), trials(fresh)
    if len(first) != len(second) or (not allow_profile_changes and first != second):
        raise RuntimeError(f"Seed count or settings changed for {design}")
    before, after = (report["timing"]["fmax"] for report in (previous, fresh))
    if after < before:
        raise RuntimeError(f"Clock regression for {design}: {before} to {after} MHz")
    old, new = (Path(report["bitstream"]).parent for report in (previous, fresh))
    for name in ("synth.json", "synth_formal.json", "pins.pcf", "pins.lpf", "pins.pdc"):
        a, b = old / name, new / name
        if name != "synth.json" and not (a.exists() or b.exists()):
            continue
        if not a.is_file() or not b.is_file() or a.read_bytes() != b.read_bytes():
            raise RuntimeError(f"{name} changed for {design}")
    if simulation_counts(old) != simulation_counts(new) or bitwise_testbench(old) != bitwise_testbench(new):
        raise RuntimeError(f"Simulation coverage or stimulus changed for {design}")
    return before, after


def compare_seed_config(old, new, name, design):
    files = [name + ext for ext in (".asc", ".config", ".fasm")
             if (old / (name + ext)).exists() or (new / (name + ext)).exists()]
    if (len(files) != 1 or not (old / files[0]).is_file() or not (new / files[0]).is_file()
            or (old / files[0]).read_bytes() != (new / files[0]).read_bytes()):
        raise RuntimeError(f"Missing or changed configuration for {design} {name}")


def compare_profiles(folder, previous, fresh, design):
    """Check a fixed trial budget with changed placement or routing options."""
    compare_route_quality(previous, fresh, design, allow_profile_changes=True)
    old, new = (Path(r["bitstream"]).parent for r in (previous, fresh))
    changed = []
    for a, b in zip(previous["seeds"], fresh["seeds"]):
        seed = a["seed"]
        if not all(isinstance(r["routing"], str) and r["routing"].strip() for r in (a, b)):
            raise RuntimeError(f"Missing profile for {design} seed {seed}")
        if a["routing"] != b["routing"]:
            changed.append(seed)
            continue
        # Unchanged trials still have to reproduce the same route and clock.
        name = f"s{seed}"
        if a["mhz"] != b["mhz"]:
            raise RuntimeError(f"Clock changed on an unchanged profile for {design} {name}")
        compare_routed_json(old, new, name + "_post.json", design)
        compare_seed_config(old, new, name, design)
    return changed, _replay_gate_models(folder, previous, fresh)


def check_synthesis_export(before, after):
    """Permit removal of unused black-box declarations only."""
    old, new = before["modules"], after["modules"]
    used = {cell["type"] for mod in old.values() for cell in mod["cells"].values()}
    removed = old.keys() - new.keys()
    for name in removed:
        attrs = old[name].get("attributes", {})
        if (name in used or "top" in attrs
                or not re.fullmatch("0*1", str(attrs.get("blackbox", "")))):
            raise RuntimeError(f"Removed a required module: {name}")
    if {**before, "modules": {k: v for k, v in old.items() if k not in removed}} != after:
        raise RuntimeError("Changed synthesis data outside unused black boxes")
    return len(removed)


def canonical_wires(netlist, work=None):
    """Number wire IDs by first occurrence. Constants and bus ordering remain significant."""
    for mod in netlist["modules"].values():
        # nextpnr records absolute paths to generated pin constraints. Compare
        # their relative names and contents across independent build directories.
        if work is not None:
            settings = mod.get("settings", {})
            for ext in ("pcf", "lpf", "pdc"):
                key = f"input/{ext}"
                path = work / f"pins.{ext}"
                if settings.get(key) == str(path):
                    settings[key] = (path.name, hashlib.sha256(path.read_bytes()).hexdigest())
        numbers = {}

        def rename(bits):
            for i, bit in enumerate(bits):
                if type(bit) is int:
                    bits[i] = numbers.setdefault(bit, len(numbers) + 2)

        for section in ("ports", "netnames"):
            for name in sorted(mod[section]):
                rename(mod[section][name]["bits"])
        for name in sorted(mod["cells"]):
            connections = mod["cells"][name]["connections"]
            for pin in sorted(connections):
                rename(connections[pin])
    return netlist


def compare_routed_json(old, new, filename, design, *, compact_verification=False):
    """Check connectivity and metadata, including non-winning seed exports."""
    files = [work / filename for work in (old, new)]
    if not all(path.is_file() for path in files):
        raise RuntimeError(f"Missing {filename} for {design}")
    a, b = (canonical_wires(json.loads(path.read_bytes()), path.parent) for path in files)
    if compact_verification and filename == "post_route.json":
        # Predict the exact verification input from the baseline. The raw
        # winner and all per-seed netlists still require full route metadata.
        for module in a["modules"].values():
            for net in module["netnames"].values():
                attrs = net.get("attributes", {})
                if isinstance(attrs.get("ROUTING"), str):
                    attrs["ROUTING"] = ""
    if a != b:
        raise RuntimeError(f"{filename} connectivity or metadata changed for {design}")
    return dict(before=files[0].stat().st_size, after=files[1].stat().st_size)


def compare_expansion(fast, expanded, forced, design):
    """Check that the search skipped only compatible, verified Fast trials."""
    compare_routes(expanded, forced, design)
    previous = Path(fast["bitstream"]).parent
    work = Path(expanded["bitstream"]).parent
    control = Path(forced["bitstream"]).parent
    settings = {s["seed"]: s["routing"] for s in forced["seeds"]}
    eligible = [s["seed"] for s in fast["seeds"]
                if s["routing"] == settings.get(s["seed"])]
    if fast["verdict"] != "Verified" or fast["selected_seed"] not in eligible:
        eligible = []
    kept = forced["selected_seed"] in eligible
    if expanded["reused_seeds"] != eligible or expanded["verification_reused"] != kept:
        raise RuntimeError(f"Incorrect seed or verification reuse for {design}")
    for seed in settings:
        name = f"s{seed}_post.json"
        if (work / name).exists() == (seed in eligible):
            raise RuntimeError(f"Unexpected routing work for {design} seed {seed}")
        source = previous if seed in eligible else work
        compare_routed_json(source, control, name, design)
    for name in ("post_pnr.json", "post_route.json"):
        # A restored winner retains its original absolute pin-file path. Require
        # the same bytes, then resolve that path against the original run.
        if kept and (work / name).read_bytes() != (previous / name).read_bytes():
            raise RuntimeError(f"Restored {name} changed for {design}")
        compare_routed_json(previous if kept else work, control, name, design)
    for name in ("post_pnr.v", "check_tb.v"):
        if (work / name).read_bytes() != (control / name).read_bytes():
            raise RuntimeError(f"Expanded {name} differs for {design}")


def compare_netlists(previous, fresh, design, *, compact_verification=False):
    """Cross-check the native engine from synthesis through the generated gate model."""
    compare_routes(previous, fresh, design)
    old, new = (Path(report["bitstream"]).parent for report in (previous, fresh))
    sizes = {}
    for name in ("synth.json", "synth_formal.json"):
        a, b = (work / name for work in (old, new))
        count = check_synthesis_export(json.loads(a.read_bytes()), json.loads(b.read_bytes()))
        sizes[name] = dict(before=a.stat().st_size, after=b.stat().st_size, removed=count)
    for name in ("post_pnr.json", "post_route.json"):
        sizes[name] = compare_routed_json(old, new, name, design, compact_verification=compact_verification)
    if compact_verification:
        winner = new / f"s{fresh['selected_seed']}_post.json"
        if winner.read_bytes() != (new / "post_pnr.json").read_bytes():
            raise RuntimeError(f"Saved netlist differs from the selected seed for {design}")
    if simulation_counts(old) != simulation_counts(new):
        raise RuntimeError(f"Simulation counts changed for {design}")
    if bitwise_testbench(old) != bitwise_testbench(new):
        raise RuntimeError(f"Different generated stimuli or comparison logic for {design}")
    for name in ("post_pnr.v", "gate_check.v"):
        if (old / name).read_bytes() != (new / name).read_bytes():
            raise RuntimeError(f"{name} changed for {design}")
    for row in previous["seeds"]:
        base = f"s{row['seed']}"
        name = base + "_post.json"
        sizes[name] = compare_routed_json(old, new, name, design)
        compare_seed_config(old, new, base, design)
    return sizes


def check_compact_json(report):
    """Check the actual writers in a bundle, including routes that did not win."""
    work = Path(report["bitstream"]).parent

    def read(name):
        path = work / name
        if not path.is_file():
            raise RuntimeError(f"Missing netlist {path}")
        data = path.read_bytes()
        body = data.rstrip(b"\r\n")
        if b"\n" in body or b"\r" in body:
            raise RuntimeError(f"Expected compact JSON in {path}")
        netlist = json.loads(data)
        if not isinstance(netlist, dict) or not isinstance(netlist.get("modules"), dict) or not netlist["modules"]:
            raise RuntimeError(f"Empty netlist in {path}")
        return data

    read("synth.json")
    selected = report["selected_seed"]
    winner = None
    total = 0
    for trial in report["seeds"]:
        if str(trial["rc"]) != "0":
            continue
        seed = trial["seed"]
        data = read(f"s{seed}_post.json")
        total += len(data)
        if seed == selected:
            winner = data
    if winner is None or winner != read("post_pnr.json"):
        raise RuntimeError(f"Winning netlist does not match seed {selected} in {work}")
    return total


def verify_existing_export(dest, fresh_dir, hit, prior_run):
    """Reject stale reports, missing artifacts and partial overwrites outside the timer."""
    work = Path(hit["bitstream"]).parent
    if work == prior_run:
        raise RuntimeError(f"Export kept a stale build report in {dest}")
    for original in fresh_dir.iterdir():
        if original.name == "build.log":
            continue
        output = dest / original.name
        source = work / original.name
        if not output.is_file() or not source.is_file() or output.read_bytes() != source.read_bytes():
            raise RuntimeError(f"Missing or incorrect export for {original.name} in {dest}")
    return work


def benchmark(args, design):
    project = ROOT / "designs" / design
    if not (project / "design.cfg").is_file() or Path(design).name != design:
        raise ValueError(f"Unknown design {design}")
    folder = args.output / design
    folder.mkdir()
    scratch = (folder / "tmp").resolve()
    scratch.mkdir()
    env = dict(os.environ, TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch))
    env.pop("FPGAFLOW_NO_CACHE", None)
    result = {"design": design}
    if args.baseline:
        old, previous = measure(args.baseline, project, folder / "baseline", "baseline",
                                dict(env, FPGAFLOW_NO_CACHE="1"))
        result.update(baseline_s=old, baseline_verdict=previous.get("verdict", "Failed"),
                      baseline_mhz=previous.get("timing", {}).get("fmax"))
    seconds, fresh = measure(args.candidate, project, folder / "fresh", "fresh", env)
    if args.require_compact_json:
        result["routed_json_bytes"] = check_compact_json(fresh)
    repeats = []
    engine_repeats = []
    if args.same_output:
        # Keep the fresh output intact for inspection. Each repeat overwrites
        # the same populated export folder, including the CLI's open log.
        shared = folder / "repeat"
        shutil.copytree(folder / "fresh", shared)
        prior_run = Path(fresh["bitstream"]).parent
        result["same_output"] = True
    for i in range(args.repeats):
        dest = shared if args.same_output else folder / f"repeat-{i}"
        elapsed, hit = measure(args.candidate, project, dest, "repeat", env)
        if args.same_output:
            prior_run = verify_existing_export(dest, folder / "fresh", hit, prior_run)
        if fresh.get("selected_seed") != hit.get("selected_seed"):
            raise RuntimeError(f"selected_seed changed on repeat {i} of {design}")
        for key in ("device", "part", "package", "sha256", "timing", "seeds", "utilization", "check", "formal"):
            if fresh[key] != hit[key]:
                raise RuntimeError(f"{key} changed on repeat {i} of {design}")
        repeats.append(elapsed)
        engine_repeats.append(hit.get("elapsed_s"))
    result.update(fresh_s=seconds, repeat_s=repeats, median_repeat_s=median(repeats),
                  mhz=fresh["timing"]["fmax"], sha256=fresh["sha256"], verdict=fresh["verdict"])
    if fresh.get("elapsed_s") is not None and None not in engine_repeats:
        result.update(engine_fresh_s=fresh["elapsed_s"], engine_repeat_s=engine_repeats,
                      engine_median_repeat_s=median(engine_repeats))
    if args.compare_high:
        flags = ["--effort", "high"]
        elapsed, expanded = measure(args.candidate, project, folder / "high", "expanded", env, flags)
        control, forced = measure(args.candidate, project, folder / "high-control", "fresh", env, flags)
        compare_expansion(fresh, expanded, forced, design)
        retained = [s["seed"] for s in fresh["seeds"]]
        if expanded["reused_seeds"] != retained or expanded["timing"]["fmax"] < fresh["timing"]["fmax"]:
            raise RuntimeError(f"High did not preserve the Normal trials for {design}")
        result.update(high_s=elapsed, forced_high_s=control, high_reused_seeds=retained,
                      high_mhz=expanded["timing"]["fmax"], high_reused_checks=expanded["verification_reused"])
        print(f"{design}  {elapsed:.3f}s High  {control:.3f}s forced  "
              f"{fresh['timing']['fmax']:.2f} to {expanded['timing']['fmax']:.2f} MHz", flush=True)
    if args.compare_fast:
        flags = ["--effort", "fast"]
        smaller, reduced = measure(args.candidate, project, folder / "fast", "smaller", env, flags)
        forced, rebuilt = measure(args.candidate, project, folder / "fast-control", "fast-control", env, flags)
        compare_routes(reduced, rebuilt, design)
        normal_routes = {s["seed"]: s["routing"] for s in fresh["seeds"]}
        requested = {s["seed"]: s["routing"] for s in rebuilt["seeds"]}
        ranked = max(fresh["seeds"], key=lambda s: (s["mhz"] or 0, -s["seed"]))["seed"]
        winner = fresh.get("selected_seed", ranked)
        if winner != ranked:
            raise RuntimeError(f"Saved route disagrees with seed ranking for {design}")
        covered = winner in requested and requested.items() <= normal_routes.items()
        if reduced["reused"] != covered:
            raise RuntimeError(f"Unexpected reuse of the winning route for {design}")
        result.update(fast_s=smaller, forced_fast_s=forced, fast_reused=covered,
                      fast_verdict=reduced["verdict"], fast_mhz=reduced["timing"]["fmax"])
        print(f"{design}  {smaller:.3f}s fast  {forced:.3f}s forced  reused winner {covered}  {reduced['verdict']}", flush=True)
    if args.compare_expansion:
        # Isolate this pair so the earlier Normal build cannot satisfy it.
        trial = folder / "expansion-tmp"
        trial.mkdir()
        isolated = dict(env, TEMP=str(trial), TMP=str(trial), TMPDIR=str(trial))
        _, initial = measure(args.candidate, project, folder / "start-fast", "fast-control",
                             isolated, ["--effort", "fast"])
        mode = "expanded" if initial["verdict"] == "Verified" else "cold"
        elapsed, expanded = measure(args.candidate, project, folder / "expanded", mode, isolated)
        compare_expansion(initial, expanded, fresh, design)
        reused = expanded["reused_seeds"]
        result.update(expanded_s=elapsed, expanded_reused_seeds=reused,
                      expanded_reused_checks=expanded["verification_reused"])
        print(f"{design}  {elapsed:.3f}s expanded  {len(reused)} trials reused  "
              f"kept winner {expanded['verification_reused']}", flush=True)
    if args.retune:
        # Use a different clock request to invalidate the full build. Compare
        # against a separate forced build with exactly the same new request.
        target = fresh["timing"]["targets"]["clock"] * 0.9
        flags = ["--freq", str(target)]
        retune, routed = measure(args.candidate, project, folder / "retune", "retune", env, flags)
        control, rebuilt = measure(args.candidate, project, folder / "control", "fresh", env, flags)
        if routed["timing"]["targets"]["clock"] != target:
            raise RuntimeError(f"Retune did not apply the requested clock for {design}")
        compare_routes(routed, rebuilt, design)
        result.update(retune_s=retune, control_s=control, retune_speedup=control / retune)
        print(f"{design}  {retune:.3f}s retuned  {control:.3f}s forced  {control / retune:.2f}x", flush=True)
    if args.baseline:
        result.update(same_bitstream=previous.get("sha256") == fresh["sha256"],
                      same_utilization=previous.get("utilization") == fresh["utilization"])
        if args.compare_netlists:
            result["netlists"] = compare_netlists(previous, fresh, design,
                                                  compact_verification=args.expect_compact_verification)
        if args.compare_profiles:
            changed, bits = compare_profiles(folder, previous, fresh, design)
            result.update(changed_profiles=changed, gate_bits_compared=bits)
        if args.compare_gates:
            result["gate_bits_compared"] = compare_gate_models(folder, previous, fresh)
        if result["baseline_verdict"] == "Verified":
            result.update(fresh_speedup=old / seconds, repeat_speedup=old / median(repeats))
    return result


def suite_summary(rows):
    """Compare the same workload under both timers, without averaging speedups."""
    if not rows:
        return
    for label, prefix in (("CLI", ""), ("Engine", "engine_")):
        fresh, repeat = prefix + "fresh_s", prefix + "median_repeat_s"
        if not all(fresh in row and repeat in row for row in rows):
            continue
        total = sum(row[fresh] for row in rows)
        restored = sum(row[repeat] for row in rows)
        ratio = f"{total / restored:.2f}x" if restored > 0 else "below timer resolution"
        count = "1 design" if len(rows) == 1 else f"{len(rows)} designs"
        yield (f"{label}  {count}  {total:.3f}s fresh  "
               f"{restored:.3f}s unchanged  {ratio}")
        # The first overwrite can be expensive even if the median hides it.
        # Compare the same set of projects and keep the original overall median.
        samples = prefix + "repeat_s"
        if all(row.get("same_output") and len(row.get(samples, ())) >= 2 for row in rows):
            first = sum(row[samples][0] for row in rows)
            later = sum(median(row[samples][1:]) for row in rows)
            yield (f"{label}  {count}  {first:.3f}s first repeat  "
                   f"{later:.3f}s later repeats (sum of medians)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("designs", nargs="*", default=DEFAULTS)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--compare-profiles", action="store_true",
                        help="allow new routing profiles but require equal trial counts, verified outputs and no clock loss")
    parser.add_argument("--compare-netlists", action="store_true",
                        help="check synthesis exports, connectivity and configurations against the baseline")
    parser.add_argument("--require-compact-json", action="store_true",
                        help="check compact synthesis and routing output from every successful seed")
    parser.add_argument("--expect-compact-verification", action="store_true",
                        help="require empty ROUTING strings in private post_route.json and the full winning export")
    parser.add_argument("--compare-gates", action="store_true",
                        help="cross-check all gate outputs against a same-bitstream baseline, including X and Z")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--same-output", action="store_true",
                        help="repeat into one populated output directory and verify every exported file")
    parser.add_argument("--compare-fast", action="store_true",
                        help="reduce effort and compare the result with a forced fast build")
    parser.add_argument("--compare-high", action="store_true",
                        help="expand Normal to High, check every route and require the original clock or better")
    parser.add_argument("--compare-expansion", action="store_true",
                        help="expand Fast to Normal and compare every route against the forced build")
    parser.add_argument("--retune", action="store_true",
                        help="compare synthesis reuse against a forced build after a clock change")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.compare_profiles and not args.baseline:
        parser.error("--compare-profiles requires --baseline")
    if args.compare_profiles and (args.compare_gates or args.compare_netlists):
        parser.error("--compare-profiles already checks gates and allows different routed netlists")
    if args.compare_netlists and not args.baseline:
        parser.error("--compare-netlists requires --baseline")
    if args.expect_compact_verification and not args.compare_netlists:
        parser.error("--expect-compact-verification requires --compare-netlists")
    if args.compare_gates and not args.baseline:
        parser.error("--compare-gates requires --baseline")
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    args.candidate = args.candidate.resolve(strict=True)
    if args.baseline:
        args.baseline = args.baseline.resolve(strict=True)
    if args.output:
        args.output = args.output.resolve()
        args.output.mkdir(parents=True, exist_ok=False)
    else:
        args.output = Path(tempfile.mkdtemp(prefix="fpgaflow-bench-"))
    print(f"Reports and logs in {args.output}", flush=True)
    rows = []
    with (args.output / "results.jsonl").open("w", encoding="utf-8") as out:
        for design in args.designs:
            result = benchmark(args, design)
            rows.append(result)
            out.write(json.dumps(result) + "\n")
            out.flush()
            print(f"{design}  {result['fresh_s']:.3f}s fresh  "
                  f"{result['median_repeat_s']:.3f}s repeat  {result['mhz']:.2f} MHz  verified", flush=True)
    for line in suite_summary(rows):
        print(line)


if __name__ == "__main__":
    main()

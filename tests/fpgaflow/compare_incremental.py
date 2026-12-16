#!/usr/bin/env python3
"""Check native incremental builds against forced builds in private project copies."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import benchmark_native as bench


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def work(report):
    return Path(report["bitstream"]).parent


def edit_case(cli, design, folder, env):
    project = folder / "project"
    shutil.copytree(ROOT / "designs" / design, project)
    source = next(p for p in sorted(project.iterdir()) if p.suffix in (".v", ".sv"))
    _, initial = bench.measure(cli, project, folder / "initial", "fresh", env)
    with source.open("ab") as f:
        f.write(b"\n// Incremental build comparison.\n")

    edited, report = bench.measure(cli, project, folder / "edited", "edited", env)
    seeds = [s["seed"] for s in initial["seeds"]]
    require(report["implementation_reused"] and not report["verification_reused"]
            and report["reused_seeds"] == seeds, f"{design} did not reuse its implementation")
    before, after = work(initial), work(report)
    require(not list(after.glob("s*_post.json")) and (after / "check.vvp").is_file(),
            f"{design} expected new simulation and no new routes")
    for name in ("synth.json", "post_pnr.json", "post_route.json", "post_pnr.v", "gate_check.v",
                 "formal.log", "best.log", "check_tb.v"):
        require((before / name).read_bytes() == (after / name).read_bytes(),
                f"{name} changed after the edit in {design}")
    require(bench.simulation_counts(before) == bench.simulation_counts(after),
            f"Simulation changed in {design}")
    repeat, hit = bench.measure(cli, project, folder / "repeat", "repeat", env)
    require(not hit["implementation_reused"] and not hit["reused_seeds"], "Stale reuse flags")
    control, forced = bench.measure(cli, project, folder / "control", "fresh", env)
    require(not forced["implementation_reused"], "Forced build reused an implementation")
    bench.compare_netlists(initial, forced, design)
    for r in (report, hit):
        bench.compare_routes(r, forced, design)
    print(f"{design} {len(seeds)} {edited:.3f} {control:.3f} {repeat:.3f}", flush=True)
    return edited, control, repeat


def guards(cli, folder, env):
    """Exercise HDL with different synthesis and simulation branches, then real pin changes."""
    project = folder / "project"
    shutil.copytree(ROOT / "designs/acc8_hx1k", project)
    flags = ["--seeds", "1"]

    def build(tag, mode):
        seconds, result = bench.measure(cli, project, folder / tag, mode, env, flags)
        print(f"{tag} {seconds:.3f}s", flush=True)
        return result

    source = project / "acc8.v"
    original = source.read_text(encoding="utf8")
    rhs = "acc[sel][23:16] - acc[sel ^ 3'd5][15:8]"
    require(original.count(rhs) == 1, "The acc8 fixture changed")

    def replace_sim(value):
        both = f"\n`ifdef SYNTHESIS\n{rhs}\n`else\n{value}\n`endif\n"
        source.write_text(original.replace(rhs, both), encoding="utf8")

    replace_sim(rhs)
    first = build("original", "fresh")
    replace_sim("8'h42")
    for attempt in range(2):
        dest = folder / f"fault-{attempt}"
        run = subprocess.run([cli, "build", project, "-o", dest, *flags], cwd=ROOT, env=env,
                             capture_output=True, timeout=180)
        require(run.returncode == 1, f"Did not reject changed RTL: {run.stdout[-500:]}")
        report = json.loads((dest / "flow.json").read_bytes())
        require(report["implementation_reused"] and report["sha256"] == first["sha256"]
                and report["check"]["state"] == "fail" and report["verdict"] == "Failed"
                and not list(work(report).glob(".verified-*")), "Stale or incorrectly verified simulation")
    print("The simulation-only fault failed twice without publishing a receipt", flush=True)

    source.write_text(original.replace(rhs, rhs.replace(" - ", " + ")), encoding="utf8")
    changed = build("logic", "edited")
    require(not changed["implementation_reused"] and changed["sha256"] != first["sha256"]
            and (work(changed) / "s1.log").exists(), "Logic edit did not reroute")
    (work(changed) / "gate_check.v").write_bytes(b"damaged")
    with source.open("ab") as f:
        f.write(b"\n// Check corruption fallback.\n")
    repaired = build("repair", "edited")
    require(not repaired["implementation_reused"] and (work(repaired) / "s1.log").exists(),
            "Damaged model was reused")
    bench.compare_routes(repaired, changed, "repair")

    def reroute(tag):
        routed = build(tag, "retune")
        forced = build(tag + "-control", "fresh")
        require(not routed["implementation_reused"] and not routed["reused_seeds"]
                and (work(routed) / "s1.log").exists(), f"{tag} skipped placement")
        bench.compare_netlists(routed, forced, tag)
        return routed

    cfg = project / "design.cfg"
    text, count = re.subn(r"(?m)^FREQ=.*$", "FREQ=80", cfg.read_text(), count=1)
    require(count == 1, "Missing target frequency")
    cfg.write_text(text)
    retuned = reroute("target")
    require(retuned["timing"]["targets"]["clock"] == 80, "Clock change was ignored")
    pins = project / "pins.pcf"
    old = pins.read_text()
    swapped = old.replace("dout[4] 1\n", "dout[4] 3\n").replace("dout[3] 3\n", "dout[3] 1\n")
    require(old != swapped, "Expected pin assignments not found")
    pins.write_text(swapped)
    remapped = reroute("pins")
    require(remapped["sha256"] != retuned["sha256"], "Pin swap was ignored")

    # Never assume that pin bytes are independent of a source with an
    # include directive. Keep it inactive so the test is valid Verilog.
    with source.open("a", encoding="utf8") as f:
        f.write('\n`ifdef UNUSED_PIN_INCLUDE\n`include "pins.pcf"\n`endif\n')
    build("possible-include", "fresh")
    pins.write_text(old)
    conservative = build("include-guard", "edited")
    require(not conservative["implementation_reused"] and (work(conservative) / "s1.log").is_file(),
            "Changed a possible HDL dependency without a fresh build")
    _, uncached = bench.measure(cli, project, folder / "uncached", "edited",
                                dict(env, FPGAFLOW_NO_CACHE="1"), flags)
    require(not uncached["implementation_reused"] and not list(work(uncached).glob(".verified-*")),
            "The cache-disable setting did not suppress lookup and publication")
    bench.compare_netlists(conservative, uncached, "uncached")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cli", type=Path)
    parser.add_argument("designs", nargs="*", default=bench.DEFAULTS)
    parser.add_argument("--guards", action="store_true", help="also run fault and constraint tests")
    args = parser.parse_args()
    cli = args.cli.resolve(strict=True)
    require("FPGAFLOW_NO_CACHE" not in os.environ, "Build reuse is disabled")
    rows = []
    print("Design Seeds Edit(s) Forced(s) Repeat(s)", flush=True)
    for design in args.designs:
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp)
            rows.append(edit_case(cli, design, Path(temp), env))
    print("Total", *(f"{sum(values):.3f}" for values in zip(*rows)), flush=True)
    if args.guards:
        with tempfile.TemporaryDirectory() as temp:
            guards(cli, Path(temp), dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp))


if __name__ == "__main__":
    main()

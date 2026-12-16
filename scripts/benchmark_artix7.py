#!/usr/bin/env python3
"""Rebuild XC7 jobs, measure external wall time and retain all logs. Never accesses a board."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

if __package__:
    from .analyze_artix7 import check_cross_assembly, image_hash, placements
else:
    from analyze_artix7 import check_cross_assembly, image_hash, placements

ROOT = Path(__file__).resolve().parents[1]
PART = "xc7a35tcpg236-1"
DESIGNS = {"counter": "counter_artix7", "crc8": "crc8_hx1k", "acc8": "acc8_ecp5", "fir": "fir_ecp5"}
EXE = ".exe" if os.name == "nt" else ""
RESULTS = ROOT / "results/artix7"


def run(cmd, folder, log, env, expected=(0,)):
    with (folder / log).open("wb") as stream:
        start = time.perf_counter()
        process = subprocess.run(cmd, cwd=folder, env=env, stdout=stream,
                                 stderr=subprocess.STDOUT, timeout=600)
        elapsed = time.perf_counter() - start
    if process.returncode not in expected:
        raise RuntimeError(f"{cmd[0]} exited {process.returncode}. See {folder / log}")
    return elapsed


def resources(report):
    usage = report["utilization"]
    clocks = report["fmax"]
    assert len(clocks) == 1
    freq = next(iter(clocks.values()))["achieved"]
    return dict(mhz=round(freq, 3), **{
        key: sum(x["used"] for k, x in usage.items() if k.startswith(prefix))
        for key, prefix in [("lut", "SLICE_LUT"), ("ff", "SLICE_FF"), ("carry", "CARRY4"),
                            ("dsp", "DSP48"), ("bram", "RAMB")]
    })


def baseline(args, folder, top, freq, env, part=PART, family="artix7", sources=None):
    kit, yosys = args.openxc7, args.yosys
    tools = kit / "bin"
    db = kit / "share/nextpnr/external/prjxray-db" / family
    # Default synth_xilinx changes the signed product extension on this FIR.
    # Exclude the faulty fold in BOTH runs. Keep DSP multiplier registers.
    synth = f"synth_xilinx -family xc7 -top {top}"
    if top == "fir":
        synth = (f"scratchpad -set xilinx_dsp.multonly 1; {synth} -run :coarse; "
                 "scratchpad -unset xilinx_dsp.multonly; xilinx_dsp -family xc7 * t:$add %d; "
                 f"{synth} -run coarse:")
    synth_env = dict(env, PATH=os.pathsep.join([str(yosys.parent), str(yosys.parent.parent / "lib"), env["PATH"]]))
    # Windows Yosys embeds unquoted absolute temporary names in ABC scripts.
    if os.name == "nt" and " " in str(args.work):
        import ctypes
        short = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(args.work), short, len(short))
        if not 0 < size < len(short) or " " in short.value:
            raise RuntimeError("This Yosys build needs a --work path without spaces for ABC")
        synth_env.update(TEMP=short.value, TMP=short.value, TMPDIR=short.value)
    pyenv = dict(env, PYTHONPATH=str(kit / "lib/python3.12/site-packages"), PYTHONDONTWRITEBYTECODE="1")
    rtl = " ".join(sources or [f"{top}.v"])
    seconds = run([yosys, "-q", "-p", f"read_verilog {rtl}; {synth}; check -assert; write_json synth.json"],
                  folder, "synth.log", synth_env)
    if args.apio_chipdb:
        route = ["--chipdb", args.apio_chipdb.resolve(), "--xdc", "pins.xdc", "--fasm", "design.fasm"]
    else:
        # Allow both current flows to reuse the measured device delay table.
        # Each builds its own in a new work directory on the first run.
        route = ["--device", part, "-o", "xdc=pins.xdc", "-o", "fasm=design.fasm",
                 "-o", f"delay-matrix={args.work / 'stock-delay.bin'}"]
    seconds += run([tools / ("nextpnr-xilinx" + EXE), *route, "--json", "synth.json", "--freq", str(freq),
                    "--seed", "1", "--timing-allow-fail", "--report", "route.report.json",
                    "--write", "post_pnr.json"], folder, "route.log", env)
    seconds += run([sys.executable, kit / "libexec/fasm2frames", "--part", part, "--db-root", db,
                    "design.fasm", "design.frames"], folder, "assemble.log", pyenv)
    seconds += run([tools / ("xc7frames2bit" + EXE), "--part_name", part, "--part_file", db / part / "part.yaml",
                    "--frm_file", "design.frames", "--output_file", "design.bit"], folder, "pack.log", env)
    return seconds


def native(args, folder, top, freq, env, mode):
    options = {"fresh": ["--rebuild", "--no-check"], "verified": ["--rebuild"], "repeat": [],
               "compare": ["--rebuild"]}
    if args.search:
        options[mode] = ["--objective", args.search, "--rebuild"]
    elif args.release_objective:
        options[mode].extend(["--objective", args.release_objective])
    compare = mode == "compare" or (args.search and args.compare_frames)
    if compare:
        env = dict(env, FPGAFLOW_OPENXC7_ASSEMBLER="compare")
    seconds = run([args.cli, "build", f"{top}.v", "pins.xdc", "--top", top, "--device", PART,
                   "--freq", str(freq), "--seeds", "1", *options[mode], "-o", "out"],
                  folder, f"{mode}.log", env, (3,) if mode == "fresh" else (0,))
    report = json.loads((folder / "out/flow.json").read_bytes())
    if report["build"] != "ok" or report["reused"] != (mode == "repeat"):
        raise RuntimeError(f"Unexpected cache or build status in {folder}")
    if args.release_objective:
        search = report.get("optimization") or {}
        if search.get("objective") != args.release_objective or not search.get("physical_luts"):
            raise RuntimeError(f"Unexpected objective in {folder}")
    if mode == "fresh" and (report["implementation_reused"] or report["synthesis_reused"]):
        raise RuntimeError("Fresh run used cached stages")
    if mode != "fresh" and report["verdict"] != "Verified":
        raise RuntimeError(f"Unverified result in {folder}")
    if compare:
        check_cross_assembly((folder / "out/pack.log").read_text(), PART)
    return seconds


def matrix_parts(all_grades):
    inventory = (ROOT / "lib/artix7.tsv").read_text().splitlines()
    parts = []
    grades = ["1", "2", "3", "2L"]
    for row in csv.DictReader((s for s in inventory if not s.startswith("#")), delimiter="\t"):
        if row["status"] == "blocked" or row["build"] == "no":
            continue
        for i, package in enumerate(row["packages"].split(",")):
            for grade in (grades if all_grades else [grades[i % len(grades)]]):
                parts.append((row["device"] + package).lower() + "-" + grade)

    return parts


def matrix_result(folder, part, compare_frames):
    """Recheck the selected image and count occupied LUT sites on a fresh build."""
    out = folder / "out"
    report = json.loads((out / "flow.json").read_bytes())
    packed = (out / "pack.log").read_text(encoding="utf8")
    if (report["part"] != part or report["verdict"] != "Verified"
            or report["check"]["state"] != "pass" or report["formal"]["state"] != "pass"
            or any(report[k] for k in ("reused", "synthesis_reused", "implementation_reused",
                                       "reused_seeds", "verification_reused"))
            or "Image readback matched" not in packed
            or hashlib.sha256((out / "design.bit").read_bytes()).hexdigest() != report["sha256"]):
        raise RuntimeError(f"Failed trial on {part}")
    if compare_frames:
        check_cross_assembly(packed, part)
    stats = resources(json.loads((out / "route.report.json").read_bytes()))
    sites = placements(out / "post_pnr.json", stats["lut"])
    usage = {u["name"]: u["used"] for u in report["utilization"]}
    if usage["LUT_SITES"] != sites:
        raise RuntimeError(f"Incorrect physical LUT count on {part}")
    return dict(part=part, image=report["sha256"], readback=True,
                simulation=report["check"]["state"], formal=report["formal"]["state"],
                **stats, sites=sites, bit_without_timestamp_sha256=image_hash(out),
                fasm_sha256=hashlib.sha256((out / "design.fasm").read_bytes()).hexdigest(),
                **({"native_reference_match": True, "bitstream_match": True} if compare_frames else {}))


def matrix(args, env):
    parts = matrix_parts(args.all_grades)

    def test_part(part):
        folder = args.work / part
        folder.mkdir()
        # Simultaneous Windows ABC jobs can choose the same temporary basename.
        local_env = dict(env, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        if args.compare_frames:
            local_env["FPGAFLOW_OPENXC7_ASSEMBLER"] = "compare"
        run([args.cli, "build", ROOT / "designs/counter_artix7/counter.v", "--device", part,
             "--top", "counter", "--freq", "100", "--seeds", "1", "--auto-pins", "--rebuild",
             "-o", "out"], folder, "build.log", local_env)
        return matrix_result(folder, part, args.compare_frames)

    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        yield from workers.map(test_part, parts)


def router_pair(previous, current, *, same_router=False):
    """Identify both routers before timing and reject a changed synthesis executable."""
    def fingerprint(folder):
        binary = folder / "xc7-router" / ("fpgaflow-xc7" + EXE)
        manifest = json.loads((binary.parent / "build.json").read_bytes())
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        if not isinstance(manifest, dict) or manifest.get("sha256") != digest:
            raise ValueError(f"Router checksum mismatch in {folder}")
        return digest

    hashes = dict(previous=fingerprint(previous), fresh=fingerprint(current))
    if (hashes["previous"] == hashes["fresh"]) != same_router:
        raise ValueError("Expected matching routers" if same_router else "Expected different Artix-7 routers")
    synth = Path("bin") / ("fpgaflow-synth" + EXE)
    digests = {hashlib.sha256((folder / synth).read_bytes()).digest() for folder in (previous, current)}
    if len(digests) != 1:
        raise ValueError("Expected identical synthesis executables")
    return hashes


def trials(args, env):
    designs = {} if args.cpu else dict(DESIGNS)
    if args.cpu or args.suite:
        designs["multi_rv"] = "rv32i_ecp5"
        # Use the exact same one-file RTL in both tools. Inline the firmware
        # so neither tool can accidentally pick up a different include path.
        src = ROOT / "designs/rv32i_ecp5"
        firmware = (ROOT / "lib/fw/fw_init_rv32i.vh").read_bytes()
        wrapper = (src / "rv32i.v").read_bytes()
        include = b'`include "fw_init_rv32i.vh"'
        if wrapper.count(include) != 1:
            raise RuntimeError("Unexpected RV32I firmware include")
        (args.work / "multi_rv.v").write_bytes(
            (src / "picorv32.v").read_bytes() + b"\n" + wrapper.replace(include, firmware))
    for index in range(args.repetitions):
        for top, project in designs.items():
            source = (args.work if top == "multi_rv" else ROOT / "designs" / project) / (top + ".v")
            xdc = RESULTS / f"{top}.xdc"
            freq = 100 if top == "counter" else 50
            order = ["oss", "fresh"] if index % 2 == 0 else ["fresh", "oss"]
            if args.previous_cli:
                order = ["previous" if m == "oss" else m for m in order]
            elif args.search:
                order = [args.search]
            elif args.apio_chipdb:
                order = ["apio"]
            elif index == 0:
                if args.check:
                    order.extend(["verified", "repeat"])
                if args.compare_frames:
                    order.append("compare")
            for mode in order:
                job = "verified" if mode == "repeat" else mode
                folder = args.work / f"{index}-{top}-{job}"
                if mode != "repeat":
                    folder.mkdir()
                    shutil.copyfile(source, folder / source.name)
                    shutil.copyfile(xdc, folder / "pins.xdc")
                if mode in ("oss", "apio"):
                    seconds = baseline(args, folder, top, freq, env)
                    output = folder
                elif mode == "previous":
                    before = argparse.Namespace(**vars(args))
                    before.cli = args.previous_cli
                    old_env = env
                    if args.previous_toolchain:
                        old_env = dict(env, FPGAFLOW_TOOLCHAIN=str(args.previous_toolchain))
                    seconds = native(before, folder, top, freq, old_env, "fresh")
                    output = folder / "out"
                else:
                    seconds = native(args, folder, top, freq, env, mode)
                    output = folder / "out"
                if (output / "design.bit").stat().st_size < 1024:
                    raise RuntimeError("Incomplete output")
                if args.compare_frames and mode not in ("oss", "apio"):
                    log = (output / "pack.log").read_text()
                    if "Native FASM conversion" not in log or "Image readback matched" not in log:
                        raise RuntimeError(f"Native assembly or readback missing from {output}")
                    if mode in ("compare", "verified", "repeat"):
                        fresh = args.work / f"{index}-{top}-fresh/out/design.fasm"
                        if fresh.read_bytes() != (output / "design.fasm").read_bytes():
                            raise RuntimeError(f"Implementation changed in {output}")
                if args.search:
                    from analyze_artix7 import placements
                    report = json.loads((output / "flow.json").read_bytes())
                    search = report["optimization"]
                    stats = resources(json.loads((output / "route.report.json").read_bytes()))
                    sites = placements(output / "post_pnr.json", stats["lut"])
                    if not search["physical_luts"] or search["objective"] != args.search:
                        raise RuntimeError(f"Missing Artix-7 optimization report in {output}")
                    for trial in search["trials"]:
                        selected = trial["mapping"] == search["selected"]
                        if selected and (sites != trial["cells"] or abs(stats["mhz"] - trial["mhz"]) > 0.011):
                            raise RuntimeError(f"Selected placement differs from mapping report in {output}")
                        yield dict(design=top, trial=index + 1, mode=mode, target_mhz=freq,
                                   mapping=trial["mapping"], sites=trial["cells"], mhz=trial["mhz"],
                                   status=trial["status"], selected=selected,
                                   verdict=report["verdict"] if selected else "",
                                   source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                                   xdc_sha256=hashlib.sha256(xdc.read_bytes()).hexdigest())
                    continue
                details = {}
                if args.previous_cli:
                    from analyze_artix7 import image_hash, netlist_hashes, placements, router_stage_times
                    report = json.loads((output / "flow.json").read_bytes())
                    stats = json.loads((output / "route.report.json").read_bytes())
                    if (report["part"] != PART or report["selected_seed"] != 1
                            or report["timing"]["targets"]["clock"] != freq
                            or report["reused"] or report["synthesis_reused"] or report["implementation_reused"]
                            or "Image readback matched" not in (output / "pack.log").read_text(encoding="utf-8")):
                        raise RuntimeError(f"Expected a fresh seed-one build and image readback in {output}")
                    synth, mapped = netlist_hashes(output)
                    details = dict(sites=placements(output / "post_pnr.json", stats["utilization"]["SLICE_LUTX"]["used"]),
                                   cli_sha256=hashlib.sha256((args.previous_cli if mode == "previous" else args.cli).read_bytes()).hexdigest(),
                                   synth_sha256=synth, placement_input_sha256=mapped,
                                   fasm_sha256=hashlib.sha256((output / "design.fasm").read_bytes()).hexdigest(),
                                   bit_without_timestamp_sha256=image_hash(output))
                    if args.previous_toolchain:
                        if "LogicRook optimized Artix-7 router" not in report["notes"]:
                            raise RuntimeError(f"Expected the optimized Artix-7 router in {output}")
                        details["router_sha256"] = args.router_hashes[mode]
                        details["pnr_s"] = round(report["seeds"][0]["seconds"], 6)
                        details.update(router_stage_times(output))
                    if args.release_objective:
                        search = report["optimization"]
                        winner, = [t for t in search["trials"] if t["mapping"] == search["selected"]]
                        if details["sites"] != winner["cells"]:
                            raise RuntimeError(f"Area winner differs from placement in {folder}")
                        details.update(objective=search["objective"], selected=search["selected"],
                                       candidates=len(search["trials"]))
                yield dict(design=top, trial=index + 1, mode=mode, seconds=round(seconds, 4),
                           **resources(json.loads((output / "route.report.json").read_bytes())), **details,
                           source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                           xdc_sha256=hashlib.sha256(xdc.read_bytes()).hexdigest())


def compare_releases(work):
    """Pair matching fresh builds by design and trial, including bitstream reproducibility."""
    from statistics import geometric_mean, median

    with (work / "results.csv").open(encoding="utf-8", newline="") as f:
        trials = list(csv.DictReader(f))
    summary = []
    fields = ("cli_sha256", "synth_sha256", "placement_input_sha256", "fasm_sha256",
              "bit_without_timestamp_sha256", "sites", "mhz", "lut", "carry", "ff", "dsp", "bram")
    if trials and "router_sha256" in trials[0]:
        fields += ("router_sha256",)
    if trials and "objective" in trials[0]:
        if len({r["objective"] for r in trials}) != 1:
            raise ValueError("Cannot compare different optimization objectives")
        fields += ("selected", "candidates")
    for name in dict.fromkeys(r["design"] for r in trials):
        runs = [r for r in trials if r["design"] == name]
        for key in ("source_sha256", "xdc_sha256"):
            if len({r[key] for r in runs}) != 1:
                raise ValueError(f"{name} has different {key} across releases")
        out = dict(design=name)
        times = {}
        for mode in ("previous", "fresh"):
            subset = [r for r in runs if r["mode"] == mode]
            if not subset or sorted(int(r["trial"]) for r in subset) != list(range(1, len(subset) + 1)):
                raise ValueError(f"Incomplete {mode} trials for {name}")
            for field in fields:
                if len({r[field] for r in subset}) != 1:
                    raise ValueError(f"Non-reproducible {field} for {mode} {name}")
            times[mode] = {int(r["trial"]): float(r["seconds"]) for r in subset}
            out[mode + "_s"] = round(median(times[mode].values()), 5)
            for key in ("sites", "mhz", "lut", "ff", "carry", "dsp", "bram"):
                out[mode + "_" + key] = subset[0][key]
        if times["previous"].keys() != times["fresh"].keys() or len(runs) != 2 * len(times["previous"]):
            raise ValueError(f"Unpaired releases for {name}")
        out["trials"] = len(times["previous"])
        out["same_synthesis"] = len({r["synth_sha256"] for r in runs}) == 1
        out["same_image"] = len({r["bit_without_timestamp_sha256"] for r in runs}) == 1
        if "router_sha256" in fields:
            out["same_fasm"] = len({r["fasm_sha256"] for r in runs}) == 1
            if not (out["same_image"] and out["same_fasm"]):
                raise ValueError(f"Router-only change affected the configuration for {name}")
        out["speedup"] = round(out["previous_s"] / out["fresh_s"], 4)
        summary.append(out)
    if not summary:
        raise ValueError("No previous-version trials")
    with (work / "release_summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=summary[0])
        writer.writeheader()
        writer.writerows(summary)
    for key in ("s", "sites", "lut", "mhz"):
        ratio = geometric_mean(float(r["fresh_" + key]) / float(r["previous_" + key]) for r in summary)
        print(f"Change vs previous LogicRook in {key} {ratio - 1:+.2%}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, default=ROOT / "gui/target/release" / ("fpgaflow" + EXE))
    parser.add_argument("--openxc7", type=Path, required=True)
    parser.add_argument("--yosys", type=Path, help="stock Yosys executable from OSS CAD Suite")
    previous = parser.add_mutually_exclusive_group()
    previous.add_argument("--previous-cli", type=Path,
                          help="alternate fresh builds between this prior LogicRook binary and --cli")
    previous.add_argument("--previous-toolchain", type=Path,
                          help="compare two installed Artix-7 routers with the same CLI and synthesizer")
    parser.add_argument("--work", type=Path, required=True, help="new work directory")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--check", action="store_true", help="also measure fully verified and identical repeat runs")
    parser.add_argument("--jobs", type=int, default=1, help="concurrent builds for --matrix only")
    parser.add_argument("--apio-chipdb", type=Path, help="run just the older Apio flow with this external part database")
    parser.add_argument("--matrix", action="store_true", help="check each package on a trial design")
    parser.add_argument("--cpu", action="store_true", help="benchmark PicoRV32 with the repository firmware separately")
    parser.add_argument("--suite", action="store_true", help="include PicoRV32 in the main benchmark")
    parser.add_argument("--compare-frames", action="store_true", help="compare native and reference frames and bitstreams for each design")
    parser.add_argument("--search", choices=("balanced", "automatic", "minimum-area"),
                        help="run a checked mapping search per design and report physical placements")
    parser.add_argument("--release-objective", choices=("balanced", "automatic", "minimum-area"),
                        help="use the same mapping search in both release builds")
    parser.add_argument("--all-grades", action="store_true", help="exercise each package at every listed grade")
    args = parser.parse_args()
    if sum((args.cpu, args.matrix, args.suite)) > 1:
        parser.error("Choose one of --cpu, --suite or --matrix")
    if args.compare_frames and args.apio_chipdb:
        parser.error("--compare-frames requires the current tools")
    if args.search and (args.matrix or args.apio_chipdb):
        parser.error("--search requires the current tools and the design benchmark")
    if args.previous_toolchain:
        args.previous_cli = args.cli
        args.previous_toolchain = args.previous_toolchain.resolve()
    if args.release_objective and not args.previous_cli:
        parser.error("--release-objective requires --previous-cli or --previous-toolchain")
    if args.previous_cli and (args.matrix or args.yosys or args.search or args.apio_chipdb or args.check or args.compare_frames):
        parser.error("Release comparisons require fresh, unchecked LogicRook builds")
    if not args.matrix and (not (args.search or args.yosys or args.previous_cli) or args.repetitions < 1):
        parser.error("Supply --yosys, --previous-cli, --previous-toolchain or --search and a positive repetition count")
    for key in ("cli", "openxc7", "work", "yosys", "previous_cli"):
        if getattr(args, key):
            setattr(args, key, getattr(args, key).resolve())
    args.work.mkdir(parents=True)
    env = dict(os.environ, FPGAFLOW_OPENXC7=str(args.openxc7), OPENXC7_PYTHON=sys.executable,
               TEMP=str(args.work), TMP=str(args.work), TMPDIR=str(args.work), FPGAFLOW_FORMAL_TIMEOUT="90")
    if args.previous_cli:
        shared = Path(os.environ.get("FPGAFLOW_TOOLCHAIN", args.cli.parent / "toolchain"))
        if args.previous_toolchain:
            try:
                args.router_hashes = router_pair(args.previous_toolchain, shared)
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
            env["FPGAFLOW_OPENXC7_ROUTER"] = "optimized"
        elif not shared.is_dir() or not args.previous_cli.is_file() or args.cli.samefile(args.previous_cli):
            parser.error("Use two distinct binaries and an installed shared FPGAFLOW_TOOLCHAIN")
        env["FPGAFLOW_TOOLCHAIN"] = str(shared.resolve())
    writer = None
    with (args.work / "results.csv").open("w", newline="", encoding="utf-8") as output:
        for row in matrix(args, env) if args.matrix else trials(args, env):
            if writer is None:
                writer = csv.DictWriter(output, fieldnames=list(row))
                writer.writeheader()
            writer.writerow(row)
            output.flush()
            print({k: v for k, v in row.items() if len(str(v)) < 64}, flush=True)
    if args.previous_cli:
        compare_releases(args.work)


if __name__ == "__main__":
    main()

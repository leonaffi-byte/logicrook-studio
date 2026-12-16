#!/usr/bin/env python3
"""Compare fresh Gowin objectives or Fast build releases, including bitstream generation."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics

from benchmark_gowin import DESIGNS, EXE, ROOT, TARGETS, digest, measure, run, short
from compare_gowin_area import embedded_registers

MODES = ("minimum-area", "fast-build")
RELEASES = ("baseline", "candidate")
METRICS = ("mhz", "lut4", "dff", "alu", "dsp", "embedded_dff")
FIXED = ("family", "die", "part", "top", "rtl", "cst", "target")
IDENTITY = (*METRICS, "image", "synth", "routing", "cli")


def normalized_synthesis(path, kit):
    """Ignore only the Yosys installation directory in source locations."""
    prefix = str(kit / "bin") + os.sep + "../share/yosys/"
    prefix = json.dumps(prefix, ensure_ascii=False)[1:-1].encode("utf8")
    sources = rb'"src"\s*:\s*"(?:[^"\\]|\\.)*"'
    data = re.sub(sources, lambda m: m[0].replace(prefix, b"@YOSYS_LIB@/"), path.read_bytes())
    return hashlib.sha256(data).hexdigest()


def validate(rows, *, packers=False, parity=False, checked=False):
    """Validate the full matrix before comparing equally weighted per-case medians."""
    modes = RELEASES if packers or parity else MODES
    designs = ("crc8",) if parity else DESIGNS
    cases = {(family, top): {mode: {} for mode in modes} for family in TARGETS for top in designs}
    identifiers = {}
    stable = (*FIXED, *IDENTITY, "synth_normalized") if packers else (*FIXED, *IDENTITY)
    for row in rows:
        family, top, mode = row["family"], row["top"], row["mode"]
        if (family, top) not in cases or mode not in modes:
            raise ValueError("Unexpected device, design or objective")
        if packers and (not re.fullmatch("[a-f0-9]{64}", row["packer"])
                        or identifiers.setdefault(mode + "_packer", row["packer"]) != row["packer"]):
            raise ValueError(f"Changed packer for {mode}")
        if packers and not re.fullmatch("[a-f0-9]{64}", row["synth_normalized"]):
            raise ValueError(f"Missing normalized synthesis hash for {mode}")
        output = cases[family, top][mode]
        index = int(row["sample"])
        if (index in output or not math.isfinite(float(row["seconds"])) or float(row["seconds"]) <= 0
                or not math.isfinite(float(row["mhz"])) or float(row["mhz"]) < float(row["target"])
                or float(row["target"]) != (100 if top == "counter" else 50)
                or (row["die"], row["part"]) != TARGETS[family]
                or any(int(row[k]) < 0 for k in METRICS if k != "mhz")
                or row["check"] != ("verified" if index == 0 or checked else "matched")
                or any(not re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("image", "rtl", "cst", "synth", "cli"))
                or identifiers.setdefault(mode, row["cli"]) != row["cli"]):
            raise ValueError(f"Invalid trial for {family}/{top}/{mode}")
        output[index] = row
    results = []
    count = len(rows) // (len(cases) * len(modes))
    for (family, top), data in cases.items():
        if count < 2 or any(set(m) != set(range(count)) for m in data.values()):
            raise ValueError(f"Incomplete trials for {family}/{top}")
        base, fast = (m[0] for m in data.values())
        if (any(base[k] != fast[k] for k in FIXED)
                or int(base["dff"]) + int(base["embedded_dff"]) != int(fast["dff"]) + int(fast["embedded_dff"])
                or base["dsp"] != fast["dsp"]):
            raise ValueError(f"Changed inputs, register or multiplier count for {family}/{top}")
        times = []
        for trials in data.values():
            if any(r[k] != trials[0][k] for r in trials.values() for k in stable):
                raise ValueError(f"Trial differs from verified build for {family}/{top}")
            times.append(statistics.median(float(trials[i]["seconds"]) for i in range(1, count)))
        if parity:
            if (any(base[k] != fast[k] for k in ("synth", "dff", "alu", "dsp", "embedded_dff", "routing"))
                    or base["routing"] != "Gowin Router2"):
                raise ValueError(f"Parity comparison changed synthesis or register counts for {family}")
            results.append(dict(family=family, part=base["part"], top=top,
                                baseline_s=times[0], candidate_s=times[1], speedup=round(times[0] / times[1], 5),
                                baseline_mhz=base["mhz"], candidate_mhz=fast["mhz"],
                                baseline_lut4=base["lut4"], candidate_lut4=fast["lut4"], dff=base["dff"]))
            continue
        if packers:
            if any(base[k] != fast[k] for k in (*METRICS, "image", "routing", "synth_normalized")):
                raise ValueError(f"Packer comparison changed the result for {family}/{top}")
            results.append(dict(family=family, top=top, part=base["part"],
                                baseline_s=times[0], candidate_s=times[1], speedup=round(times[0] / times[1], 5),
                                **{k: base[k] for k in (*METRICS, "image")}))
            continue
        results.append(dict(family=family, top=top, part=base["part"], area_s=times[0], fast_s=times[1],
                            speedup=round(times[0] / times[1], 5),
                            **{label + "_" + k: r[k] for label, r in (("area", base), ("fast", fast)) for k in METRICS},
                            same_synth=base["synth"] == fast["synth"], same_image=base["image"] == fast["image"]))
    return results


def benchmark(args, folder, family, top, mode, sample, cst, *, polynomial=None):
    die, part = TARGETS[family]
    path = folder / f"{mode}-{sample}"
    path.mkdir()
    temp = str(short(path))
    suite = short(args.suite)
    env = dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp, PYTHONDONTWRITEBYTECODE="1",
               FPGAFLOW_GOWIN=str(suite), FPGAFLOW_GOWIN_PACKER="optimized")
    baseline = mode in ("minimum-area", "baseline")
    cli = args.baseline if baseline else args.cli
    objective = "fast-build" if args.packers or args.parity else mode
    extra = {}
    if args.packers:
        kit = args.baseline_toolchain if baseline else args.toolchain
        env["FPGAFLOW_TOOLCHAIN"] = str(kit)
        extra["packer"] = digest(kit / "gowin-pack/build.json")
    src = top + ".v"
    source = ROOT / "designs" / DESIGNS[top] / src
    if polynomial:
        data = source.read_bytes()
        if data.count(b"32'hedb88320") != 1:
            raise ValueError("Expected the CRC-32 feedback polynomial")
        (path / src).write_bytes(data.replace(b"32'hedb88320", b"32'h" + polynomial.encode("ascii")))
    else:
        shutil.copyfile(source, path / src)
    freq = 100 if top == "counter" else 50
    cmd = [cli, "build", src, "--top", top, "--device", f"{die}:{part}", "--freq", str(freq),
           "--objective", objective, "--seeds", "3" if polynomial else "1", "--rebuild", "-o", "out"]
    if not cst.exists():
        cmd.append("--auto-pins")
    else:
        shutil.copyfile(cst, path / "pins.cst")
        cmd.append("pins.cst")
    verify = not sample or args.checked
    if not verify:
        cmd.append("--no-check")
    elapsed = run(cmd, path, "build.log", env, (0,) if verify else (3,))
    out = path / "out"
    if not cst.exists():
        shutil.copyfile(out / "pins.cst", cst)
    stats = measure(out, die, part, digest(cst), checked=verify, native=True)
    info = json.loads((out / "flow.json").read_bytes())
    log = (out / "best.log").read_text(encoding="utf8", errors="replace")
    seeds = sorted(info["seeds"], key=lambda s: s["seed"])
    if [s["seed"] for s in seeds] != ([1, 2, 3] if polynomial else [1]):
        raise ValueError(f"Unexpected seed list in {out}")
    [seed] = [s for s in seeds if s["seed"] == info["selected_seed"]]
    if polynomial:
        if any(s["rc"] != "0" or s["routing"] != "Gowin Router2"
               or not math.isfinite(s["mhz"]) or s["mhz"] < freq for s in seeds):
            raise ValueError(f"Missing or incomplete timing for {out}")
        if abs(stats["mhz"] - seed["mhz"]) > 0.011:
            raise ValueError(f"Selected seed differs from report for {out}")
        extra.update(polynomial=polynomial, selected=seed["seed"],
                     **{f"seed{s['seed']}_mhz": s["mhz"] for s in seeds})
    expected = "Gowin Fast build" if objective == "fast-build" else "Gowin Minimum area"
    if not any(n.startswith(expected) for n in info["notes"]):
        raise ValueError(f"Missing objective in {out}")
    if (info["timing"]["state"] != "met"
            or stats["target"] != freq or "Hold/min time violation" in log or "using dedicated routing." in log
            or info["verification_reused"] or not re.search(r"Paired \d+ arithmetic sums with local registers", log)):
        raise ValueError(f"Check seed, timing, arithmetic placement and clock route for {path}")
    routed = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]["cells"]
    if args.parity and ((out / "route_input.json").exists() == baseline
                        or any("Shared XOR terms" in note for note in info["notes"]) == baseline):
        raise ValueError(f"Unexpected parity mapping in {out}")
    if args.parity and verify:
        sim = (out / "check.log").read_text(encoding="utf8", errors="replace")
        proof = (out / "formal.log").read_text(encoding="utf8", errors="replace")
        if (not re.search(r"cycles=2000 compared=[1-9]\d* unknown=0 mismatches=0", sim)
                or "400 matched registers" not in info["formal"]["line"]
                or "SAT proof finished - no model found: SUCCESS!" not in proof):
            raise ValueError(f"Incomplete CRC proof in {out}")
    embedded = embedded_registers(out, top, routed)
    if args.packers:
        extra["synth_normalized"] = normalized_synthesis(out / "synth.json", kit)
        log = (out / "pack.log").read_text(encoding="utf8", errors="replace")
        if ("uncompressed frames in batches" in log) != (mode == "candidate"):
            raise ValueError(f"Unexpected image writer in {out}")
    if not sample and not baseline:
        stock = dict(env, PATH=os.pathsep.join([str(suite / "bin"), str(suite / "lib"), env["PATH"]]),
                     YOSYSHQ_ROOT=str(suite), PYTHON_EXECUTABLE=str(suite / "lib" / ("python3" + EXE)))
        run([suite / "bin" / ("gowin_pack" + EXE), "-d", die, "-o", "stock.fs",
             "out/post_pnr.json"], path, "repack.log", stock)
        if digest(path / "stock.fs") != stats["image"]:
            raise ValueError(f"Reference packer differs for {path}")
    return dict(family=family, die=die, part=part, top=top, mode=mode, sample=sample, seconds=round(elapsed, 6),
                **stats, embedded_dff=embedded, routing=seed["routing"], check="verified" if verify else "matched",
                rtl=digest(path / src), synth=digest(out / "synth.json"), cli=digest(cli), **extra)


def parity_routes(args):
    """Verify the winning image and record each attempted seed for two CRC polynomials."""
    args.parity = True
    rows = []
    for family in TARGETS:
        for poly in ("edb88320", "82f63b78"):
            folder = args.work / family / poly
            folder.mkdir(parents=True)
            pair = [benchmark(args, folder, family, "crc8", mode, 0, folder.parent / "pins.cst",
                              polynomial=poly) for mode in RELEASES]
            if any(pair[0][k] != pair[1][k] for k in (*FIXED, "synth", "dff", "alu", "dsp")):
                raise ValueError(f"Different inputs or register counts on {family}, {poly}")
            for row in pair:
                del row["seconds"], row["sample"]
            rows.extend(pair)
            print(family, poly, "verified", flush=True)
    with (args.work / "routes.csv").open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "baseline", "suite", "work"):
        parser.add_argument("--" + name, type=lambda x: Path(x).resolve(), required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--checked", action="store_true", help="Include simulation and formal proof in timed trials")
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--parity-routes", action="store_true",
                            help="Verify three-seed CRC-32 and CRC-32C builds on both releases")
    comparison.add_argument("--parity", action="store_true", help="Compare Fast build on the three CRC targets")
    comparison.add_argument("--packers", action="store_true", help="Use Fast build for both packer releases")
    for name in ("baseline-toolchain", "toolchain"):
        parser.add_argument("--" + name, type=lambda x: Path(x).resolve())
    args = parser.parse_args()
    if args.packers:
        if not args.toolchain or not args.baseline_toolchain:
            parser.error("--packers requires --baseline-toolchain and --toolchain")
    elif args.toolchain or args.baseline_toolchain:
        parser.error("The separate toolchain options require --packers")
    modes = RELEASES if args.packers or args.parity else MODES
    if args.repetitions < 1 or args.work.exists():
        parser.error("Use at least one timed repetition and a new work directory")
    args.work.mkdir(parents=True)
    if args.parity_routes:
        return parity_routes(args)
    rows = []
    with (args.work / "trials.csv").open("x", encoding="utf8", newline="") as stream:
        for family in TARGETS:
            for top in (("crc8",) if args.parity else DESIGNS):
                folder = args.work / family / top
                folder.mkdir(parents=True)
                for i in range(args.repetitions + 1):
                    for mode in modes if i % 2 == 0 else modes[::-1]:
                        row = benchmark(args, folder, family, top, mode, i, folder / "pins.cst")
                        if not rows:
                            writer = csv.DictWriter(stream, list(row), lineterminator="\n")
                            writer.writeheader()
                        rows.append(row)
                        writer.writerow(row)
                        stream.flush()
                print(family, top, "finished", flush=True)
    results = validate(rows, packers=args.packers, parity=args.parity, checked=args.checked)
    with (args.work / "summary.csv").open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, list(results[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    print("Geometric mean speedup", statistics.geometric_mean(r["speedup"] for r in results))


if __name__ == "__main__":
    main()

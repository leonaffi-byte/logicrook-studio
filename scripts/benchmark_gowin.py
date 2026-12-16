#!/usr/bin/env python3
"""Paired Gowin implementation times including bitstream generation, without hardware."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import sys

from benchmark_artix7 import ROOT, EXE, DESIGNS, run

# Generic RTL fixtures share the module name "cov". Keep separate labels
# so paired samples cannot be mixed across designs.
PRODUCTS = ("dot", "dotsgn", "mac", "macsub", "mulsgn", "mulshared", "mulinreg",
            "mulsquare", "mulcomb")
TARGETS = {
    "gw1n": ("GW1N-9C", "GW1N-LV9LQ144C6/I5"),
    "gw2a": ("GW2A-18C", "GW2A-LV18PG256C8/I7"),
    "gw5a": ("GW5A-25A", "GW5A-EV25PG256CC2/I1"),
}


def short(path):
    if os.name != "nt" or " " not in str(path):
        return path
    import ctypes
    out = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), out, len(out))
    if 0 < length < len(out) and " " not in out.value:
        return Path(out.value)
    raise ValueError("Use paths without spaces for the reference Yosys ABC scripts and packer")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(out, die, part, cst, checked=False, native=False):
    if digest(out / "pins.cst") != cst:
        raise ValueError(f"Constraint mismatch in {out}")
    settings = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]["settings"]
    if (settings["packer.chipdb"], settings["packer.partno"]) != (die, part):
        raise ValueError(f"Incorrect device in {out}")
    report = json.loads((out / "route.report.json").read_bytes())
    [clock] = report["fmax"].values()
    image = out / "design.fs"
    if not image.read_bytes().startswith(b"//CheckSum:") or image.stat().st_size < 1024:
        raise ValueError(f"Invalid configuration in {out}")
    if native or checked:
        info = json.loads((out / "flow.json").read_bytes())
        if (info["part"] != part or info["build"] != "ok" or info["sha256"] != digest(image)
                or any(info[k] for k in ("reused", "synthesis_reused", "implementation_reused"))):
            raise ValueError(f"Wrong, failed or reused build in {out}")
        if checked and (info["verdict"] != "Verified" or info["check"]["state"] != "pass"
                        or info["formal"]["state"] != "pass"):
            raise ValueError(f"Unverified build in {out}")
    scores = {k.lower(): report["utilization"][k]["used"] for k in ("LUT4", "DFF", "ALU")}
    # Count the actual multiplier primitives separately. A DSP is not a LUT.
    scores["dsp"] = sum(row["used"] for name, row in report["utilization"].items()
                        if name.startswith("MULT"))
    if scores["dsp"] and (native or checked):
        if (not info["timing"]["fmax"] or not any("Apicula" in note and "multiplier delays" in note
                                                   for note in info["notes"])):
            raise ValueError(f"Unmodeled multiplier timing in {out}. Check the {die} graph.")
    return dict(mhz=round(clock["achieved"], 3), target=clock["constraint"],
                **scores, image=digest(image), cst=cst)


def product_arcs(out, grade="C2/I1"):
    """Check the multiplier and ALU together on actual nextpnr critical paths."""
    delays = {"C2/I1": (3.337, 3.347), "C1/I0": (3.871, 3.883)}[grade]
    report = json.loads((out / "route.report.json").read_bytes())
    arcs = []
    for path in report["critical_paths"]:
        for step in path["path"]:
            port = step["from"]["port"]
            if (step["type"] == "logic" and port.startswith(("A", "B"))
                    and step["to"]["port"].startswith("DOUT")):
                expected = delays[0] if port.startswith("A") else delays[1]
                if abs(step["delay"] - expected) > 0.001:
                    raise ValueError(f"Unexpected {grade} multiplier delay at {out}")
                arcs.append(step)
    return arcs


def benchmark(args, family, top, writer, stream):
    die, part = TARGETS[family]
    folder = args.work / family / top
    folder.mkdir(parents=True)
    module = "cov" if top in PRODUCTS else top
    design = f"cov_{top}_lifcl" if top in PRODUCTS else DESIGNS[top]
    src = module + ".v"
    shutil.copyfile(ROOT / "designs" / design / src, folder / src)
    freq = 100 if top == "counter" else 50
    suite = short(args.suite)
    tools = suite / "bin"
    tmp = str(short(folder))
    env = dict(os.environ, FPGAFLOW_GOWIN=str(suite), FPGAFLOW_GOWIN_PACKER="optimized",
               FPGAFLOW_GW5A_OUTPUT_REGISTERS="off", TMP=tmp, TEMP=tmp, TMPDIR=tmp, PYTHONDONTWRITEBYTECODE="1")
    stock = dict(env, PATH=os.pathsep.join([str(tools), str(suite / "lib"), env["PATH"]]),
                 YOSYSHQ_ROOT=str(suite), PYTHON_EXECUTABLE=str(suite / "lib" / ("python3" + EXE)))
    cmd = [args.cli, "build", src, "--top", module, "--device", die + ":" + part, "--freq", str(freq),
           "--objective", args.objective, "--seeds", "1", "--rebuild", "-o", "out"]
    run([*cmd, "--auto-pins"], folder, "check.log", env)
    pins = folder / "out/pins.cst"
    cst = digest(pins)
    proof = measure(folder / "out", die, part, cst, True)
    if family == "gw5a" and top in PRODUCTS:
        if not proof["dsp"] or not product_arcs(folder / "out"):
            raise ValueError(f"No timed hard product on the critical path for {top}")
    times = {"stock": [], "native": []}
    data = {}
    for i in range(args.repetitions + 1):
        for mode in (["native", "stock"] if i % 2 else ["stock", "native"]):
            dest = folder / f"{mode}-{i}"
            dest.mkdir()
            shutil.copyfile(folder / src, dest / src)
            shutil.copyfile(pins, dest / "pins.cst")
            if mode == "stock":
                synth = f"read_verilog {src}; synth_gowin -family {family} -top {module}; write_json synth.json"
                seconds = run([tools / ("yosys" + EXE), "-q", "-p", synth], dest, "synth.log", stock)
                seconds += run([tools / ("nextpnr-himbaechel" + EXE), "--device", part,
                                "--vopt", "family=" + die, "--vopt", "cst=pins.cst",
                                "--json", "synth.json", "--write", "post_pnr.json",
                                "--report", "route.report.json", "--freq", str(freq),
                                "--seed", "1", "--timing-allow-fail"], dest, "route.log", stock)
                seconds += run([tools / ("gowin_pack" + EXE), "-d", die, "-o", "design.fs",
                                "post_pnr.json"], dest, "pack.log", stock)
                out = dest
            else:
                seconds = run([*cmd, "pins.cst", "--no-check"], dest, "build.log", env, (3,))
                out = dest / "out"
            values = measure(out, die, part, cst, native=mode == "native")
            if (values["target"] != freq or data.setdefault(mode, values) != values
                    or (mode == "native" and values != proof)):
                raise ValueError(f"Changed timing, utilization or bitstream in {out}")
            if i:
                times[mode].append(seconds)
            writer.writerow(dict(family=family, die=die, part=part, top=top, mode=mode,
                                 sample=i, seconds=round(seconds, 6), **values))
            stream.flush()
    a, b = (statistics.median(times[key]) for key in ("stock", "native"))
    return dict(family=family, die=die, part=part, top=top, stock_s=round(a, 5),
                native_s=round(b, 5), speedup=round(a / b, 4),
                **{f"{m}_{k}": data[m][k] for k in ["mhz", "lut4", "dff", "alu", "dsp"] for m in times},
                identical_image=data["native"]["image"] == data["stock"]["image"],
                timing_comparable=data["stock"]["dsp"] == 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["cli", "suite", "work"]:
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--objective", choices=["performance", "minimum-area", "fast-build"], default="performance")
    parser.add_argument("--top", choices=[*DESIGNS, *PRODUCTS], action="append")
    parser.add_argument("--family", choices=TARGETS, action="append")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("Use at least one timed sample")
    args.work.mkdir(parents=True)
    failed = []
    with (args.work / "trials.csv").open("x", newline="", encoding="utf8") as stream, \
            (args.work / "summary.csv").open("x", newline="", encoding="utf8") as summary:
        fields = "family die part top mode sample seconds mhz target lut4 dff alu dsp image cst"
        writer = csv.DictWriter(stream, fieldnames=fields.split(), lineterminator="\n")
        writer.writeheader()
        table = None
        for family in args.family or TARGETS:
            for top in args.top or ["counter", "crc8", "acc8"]:
                try:
                    result = benchmark(args, family, top, writer, stream)
                except (RuntimeError, ValueError, KeyError, OSError) as error:
                    failed.append((family, top))
                    print(f"Failed {family} {top}: {error}", file=sys.stderr, flush=True)
                    continue
                if table is None:
                    table = csv.DictWriter(summary, fieldnames=result, lineterminator="\n")
                    table.writeheader()
                table.writerow(result)
                summary.flush()
                print(family, top, result["speedup"], flush=True)
    if failed:
        raise SystemExit(f"Failed benchmarks: {failed}")


if __name__ == "__main__":
    main()

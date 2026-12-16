#!/usr/bin/env python3
"""Compare Gowin Performance and Minimum area on identical RTL and constraints, including synthesis changes."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil

from benchmark_gowin import DESIGNS, EXE, ROOT, TARGETS, digest, measure, run, short


def embedded_registers(out, top, routed):
    """Account for each removed DFFR using its actual packed destination."""
    if not (out / "route_input.json").is_file():
        return 0
    source, mapped = (json.loads((out / name).read_bytes())["modules"][top]["cells"]
                      for name in ("synth.json", "route_input.json"))
    removed = source.keys() - mapped.keys()
    if top == "crc8" and removed and all(source[k]["type"].startswith("LUT") for k in removed):
        # The parity mapper may only remove/rewrite LUTs. No register moves.
        def fixed(cells):
            return {k: c for k, c in cells.items() if not c["type"].startswith("LUT")}
        if (mapped.keys() - source.keys() or fixed(source) != fixed(mapped)
                or any(c["type"].startswith("LUT") and c["type"] != "LUT4" for c in mapped.values())):
            raise ValueError(f"Unexpected non-LUT change in {out}")
        return 0
    if mapped.keys() - source.keys() or any(source[k]["type"] != "DFFR" for k in removed):
        raise ValueError(f"Unexpected placement input change in {out}")
    transfers = set()
    for name, cell in mapped.items():
        if source[name] == cell:
            continue
        if (cell["type"] != "MULT18X18" or cell["parameters"] != {"OUT_REG": "1", "MULT_RESET_MODE": "SYNC"}
                or routed[name]["parameters"] != cell["parameters"]):
            raise ValueError(f"Unexpected output register on {name}")
        pins = cell["connections"]
        for old, new in zip(source[name]["connections"]["DOUT"], pins["DOUT"], strict=True):
            if old != new:
                transfers.add((old, new, pins["CLK"][0], pins["RESET"][0]))
    expected = {tuple(source[k]["connections"][p][0] for p in ("D", "Q", "CLK", "RESET")) for k in removed}
    if len(expected) != len(removed) or expected != transfers:
        raise ValueError(f"Missing output registers in {out}")
    return len(transfers)


def pair(args, family, top):
    die, part = TARGETS[family]
    src = top + ".v"
    base = args.work / family / top
    base.mkdir(parents=True)
    suite = short(args.suite)
    freq = 100 if top == "counter" else 50
    values = {}
    images = {}
    for mode in ("performance", "minimum-area"):
        dest = base / mode
        dest.mkdir()
        source = ROOT / "designs" / DESIGNS[top] / src
        shutil.copyfile(source, dest / src)
        tmp = str(short(dest))
        env = dict(os.environ, FPGAFLOW_GOWIN=str(suite), TMP=tmp, TEMP=tmp, TMPDIR=tmp,
                   FPGAFLOW_GOWIN_PACKER="optimized", PYTHONDONTWRITEBYTECODE="1")
        cmd = [args.cli, "build", src, "--top", top, "--device", die + ":" + part, "--freq", str(freq),
               "--seeds", "1", "--auto-pins", "--objective", mode, "--rebuild", "-o", "out"]
        run(cmd, dest, "build.log", env)
        out = dest / "out"
        if mode == "performance":
            cst = digest(out / "pins.cst")
            rtl = digest(source)
        if digest(dest / src) != rtl:
            raise ValueError(f"Different RTL in {dest}")
        stats = measure(out, die, part, cst, checked=True)
        if stats["target"] != freq:
            raise ValueError(f"Frequency changed in {dest}")
        routed = json.loads((out / "post_pnr.json").read_bytes())
        stats["passthrough"] = sum("_passthrough_lut$" in name
                                   for name in routed["modules"]["top"]["cells"])
        log = (out / "best.log").read_text(encoding="utf8", errors="replace")
        match = re.search(r"Paired (\d+) arithmetic sums with local registers", log)
        if (match is not None) != (mode == "minimum-area"):
            raise ValueError(f"Unexpected placement mode in {dest}")
        if "Hold/min time violation" in log or "using dedicated routing." in log:
            raise ValueError(f"Review clock routing and hold timing in {dest}")
        summary = json.loads((out / "flow.json").read_bytes())
        if len(summary["seeds"]) != 1 or summary["selected_seed"] != 1:
            raise ValueError(f"Unexpected seed in {dest}")
        usage = {u["name"].lower(): u["used"] for u in summary["utilization"]}
        if any(usage.get(key, 0) != stats[key] for key in ("alu", "dff", "lut4")):
            raise ValueError(f"Resource summary differs from final placement in {dest}")
        prefix = "area" if match else "default"
        values.update({prefix + "_" + k: stats[k] for k in ("mhz", "lut4", "passthrough", "dff", "alu", "dsp")})
        values[prefix + "_embedded_dff"] = embedded_registers(out, top, routed["modules"]["top"]["cells"])
        values[prefix + "_synth"] = digest(out / "synth.json")
        values[prefix + "_routing"] = summary["seeds"][0]["routing"]
        images[prefix + "_sha256"] = stats["image"]
        if match:
            paired = int(match[1])
            # Repack the new placement using the unmodified suite packer.
            stock = dict(env, PATH=os.pathsep.join([str(suite / "bin"), str(suite / "lib"), env["PATH"]]),
                         YOSYSHQ_ROOT=str(suite), PYTHON_EXECUTABLE=str(suite / "lib" / ("python3" + EXE)))
            run([suite / "bin" / ("gowin_pack" + EXE), "-d", die, "-o", "stock.fs",
                 "out/post_pnr.json"], dest, "repack.log", stock)
            if digest(dest / "stock.fs") != stats["image"]:
                raise ValueError(f"Reference packer differs for {dest}")
    def logical_registers(prefix):
        return values[prefix + "_dff"] + values[prefix + "_embedded_dff"]

    if logical_registers("default") != logical_registers("area") or values["default_dsp"] != values["area_dsp"]:
        raise ValueError(f"Register or multiplier count changed in {base}")
    return dict(family=family, part=part, top=top, paired=paired, target=freq, rtl=rtl, cst=cst, **values,
                simulation="pass", formal="pass", stock_repack=True, **images)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["cli", "suite", "work"]:
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    jobs = [(family, top) for family in TARGETS for top in DESIGNS]
    with ThreadPoolExecutor(args.jobs) as workers, (args.work / "area.csv").open(
            "x", newline="", encoding="utf8") as stream:
        writer = None
        for result in workers.map(lambda job: pair(args, *job), jobs):
            if writer is None:
                writer = csv.DictWriter(stream, fieldnames=result.keys(), lineterminator="\n")
                writer.writeheader()
            writer.writerow(result)
            stream.flush()
            print(result["family"], result["top"], result["default_lut4"], result["area_lut4"], flush=True)


if __name__ == "__main__":
    main()

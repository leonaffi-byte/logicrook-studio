#!/usr/bin/env python3
"""Audit paired 7-series or Gowin CSVs and compare their measured ratios with the project goals."""
import argparse
import csv
import math
from pathlib import Path
import re
from statistics import geometric_mean, median


def read(path):
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(samples, results):
    """Pair by family, full order code and top. Sample 0 is warmup."""
    def key(row):
        return row["family"], row["part"], row["top"]

    require(results, "Missing summary rows")
    require(len(results) == len({key(r) for r in results}), "Duplicate summary rows")
    require({key(r) for r in results} == {key(r) for r in samples}, "Incomplete benchmark matrix")
    resource, constraint = ("sites", "xdc") if "stock_sites" in results[0] else ("lut4", "cst")
    metrics = ["mhz", resource, "ff", "dsp"] if resource == "sites" else ["mhz", resource, "dff", "alu", "dsp"]
    ratios = []
    for result in results:
        case = key(result)
        pair = [s for s in samples if key(s) == case]
        require({r["mode"] for r in pair} == {"native", "stock"}, f"Missing build mode in {case}")
        require(len({r[constraint] for r in pair}) == len({r["target"] for r in pair}) == 1,
                f"Different constraints or target in {case}")
        require(re.fullmatch("[0-9a-f]{64}", pair[0][constraint]), f"Missing constraint hash in {case}")
        times = {}
        images = {}
        for mode in ("stock", "native"):
            rows = sorted((r for r in pair if r["mode"] == mode), key=lambda r: int(r["sample"]))
            require(len(rows) >= 2 and len(rows) * 2 == len(pair)
                    and [int(r["sample"]) for r in rows] == list(range(len(rows))),
                    f"Inconsistent warmups or trial counts in {case}")
            images[mode] = rows[0]["image"]
            require(re.fullmatch("[0-9a-f]{64}", images[mode])
                    and all(r["image"] == images[mode] for r in rows), f"Unstable image in {case}")
            for column in metrics:
                expected = float(result[f"{mode}_{column}"])
                require(all(float(row[column]) == expected for row in rows),
                        f"Inconsistent {mode} {column} in {case}")
            seconds = [float(r["seconds"]) for r in rows[1:]]
            require(all(t > 0 and math.isfinite(t) for t in seconds), f"Invalid duration in {case}")
            times[mode] = median(seconds)
            require(abs(times[mode] - float(result[mode + "_s"])) < 0.000006,
                    f"Incorrect median in {case}")
        if "identical_image" in result:
            require(result["identical_image"] == str(images["stock"] == images["native"]),
                    f"Incorrect image comparison in {case}")
        speed = times["stock"] / times["native"]
        require(abs(speed - float(result["speedup"])) < 0.0001, f"Incorrect speedup in {case}")
        freq = float(result["native_mhz"]) / float(result["stock_mhz"])
        area = int(result["native_" + resource]) / int(result["stock_" + resource])
        ratios.append((speed, freq, area))
    return resource, ratios


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="directory with summary.csv and trials.csv")
    parser.add_argument("--prefix", action="append",
                        help="filename prefix such as area_. Repeat to combine distinct design and part pairs")
    args = parser.parse_args()
    # Audit the combined rows so a design on the same part cannot be
    # counted twice simply by including a second run or objective.
    prefixes = args.prefix or [""]
    results = [row for prefix in prefixes for row in read(args.folder / (prefix + "summary.csv"))]
    trials = [row for prefix in prefixes for row in read(args.folder / (prefix + "trials.csv"))]
    resource, ratios = audit(trials, results)
    speed, freq, area = (geometric_mean(column) for column in zip(*ratios))
    # Early Gowin results predate timing_comparable. Stock nextpnr omitted
    # the standalone product arcs, including in the GW1N and GW2A filters.
    comparable = all(row.get("timing_comparable", "True") == "True"
                     and (resource != "lut4" or int(row["stock_dsp"]) == 0)
                     for row in results)
    clock = f"{100 * (freq - 1):+.2f}% estimated Fmax" if comparable else "Fmax unavailable across timing models"
    print(f"{len(ratios)} paired builds | {speed:.2f}x speed | {clock} | {100 * (area - 1):+.2f}% {resource}")
    print("Total counts across the paired builds (stock -> LogicRook)")
    columns = ["sites", "ff", "dsp"] if resource == "sites" else ["lut4", "dff", "alu", "dsp"]
    for name in columns:
        before, after = (sum(int(r[mode + "_" + name]) for r in results) for mode in ("stock", "native"))
        print(f"  {name:12s} {before:,} -> {after:,}")
    # This measures the LUT target only. ALUs, registers and DSPs have their
    # own units and cannot be added to the LUT count as an area estimate.
    print("Individual pairs meeting each target")
    print(f"  10x speed       {sum(s >= 10 for s, _, _ in ratios)}")
    if comparable:
        print(f"  +20% Fmax       {sum(f >= 1.2 for _, f, _ in ratios)}")
    print(f"  -50% LUT usage  {sum(a <= .5 for _, _, a in ratios)}")
    if comparable:
        print(f"  All three       {sum(s >= 10 and f >= 1.2 and a <= .5 for s, f, a in ratios)}")


if __name__ == "__main__":
    main()

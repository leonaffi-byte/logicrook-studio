#!/usr/bin/env python3
"""Audit a completed benchmark_artix7.py --suite --check --compare-frames run."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
from statistics import geometric_mean, median


def placements(path, count):
    """A shared A5LUT and A6LUT in one slice occupy one physical A LUT."""
    cells = json.loads(path.read_bytes())["modules"]["top"]["cells"]
    bels, sites = set(), set()
    for cell in cells.values():
        if cell["type"] != "SLICE_LUTX":
            continue
        bel = cell["attributes"]["NEXTPNR_BEL"]
        match = re.fullmatch(r"(SLICE_X\d+Y\d+/[ABCD])[56]LUT", bel)
        if match is None or bel in bels:
            raise ValueError(f"Unexpected or duplicate LUT placement {bel} in {path}")
        bels.add(bel)
        sites.add(match[1])
    if len(bels) != count:
        raise ValueError(f"LUT count does not match router report in {path}")
    return len(sites)


def placement_input(folder):
    """Choose the netlist recorded by this build, ignoring stale optional exports."""
    report = json.loads((folder / "flow.json").read_bytes())
    name = report.get("placement_input")
    if name is None:
        name = ("route_input.json" if any("route_input.json" in n for n in report["notes"])
                else "synth.json")
    if name not in ("route_input.json", "synth.json"):
        raise ValueError(f"Unknown placement input at {folder}")
    return folder / name


def image_hash(folder):
    """Keep the entire .bit file except the generator's date and time fields."""
    path = folder / "design.bit"
    image = path.read_bytes()
    timestamp = re.search(rb"c\x00\x0b\d{4}/\d\d/\d\d\x00d\x00\x09\d\d:\d\d:\d\d\x00e", image[:512])
    if timestamp is None:
        raise ValueError(f"Missing OpenXC7 date and time in {path}")
    size = timestamp.end()
    if int.from_bytes(image[size:size + 4], "big") != len(image) - size - 4:
        raise ValueError(f"Wrong payload length in {path}")
    return hashlib.sha256(image[:timestamp.start()] + image[size:]).hexdigest()


def netlist_hashes(folder):
    reference = folder / "synth.json"
    routed = placement_input(folder)
    gold = hashlib.sha256(reference.read_bytes()).hexdigest()
    if routed == reference:
        return gold, gold
    candidate = hashlib.sha256(routed.read_bytes()).hexdigest()
    if candidate == gold:
        raise ValueError(f"Supposed remap is identical to the reference at {folder}")
    return gold, candidate


def critical_path(folder, mhz):
    """Find a reported path at the achieved period on these single-clock fixtures."""
    report = json.loads((folder / "route.report.json").read_bytes())
    period = 1000 / float(mhz)
    paths = [p for p in report["critical_paths"]
             if p["from"] == p["to"] and p["from"] != "<async>"
             and abs(sum(a["delay"] for a in p["path"]) - period) < 0.001]
    if len(report["fmax"]) != 1 or not paths:
        raise ValueError(f"Cannot reconcile timing path and clock at {folder}")
    return paths[0]["path"]


def critical_stages(folder, mhz):
    path = critical_path(folder, mhz)
    cells = json.loads((folder / "post_pnr.json").read_bytes())["modules"]["top"]["cells"]
    logic = [cells[arc["from"]["cell"]]["type"] for arc in path if arc["type"] == "logic"]
    wires = [arc for arc in path if arc["type"] == "routing"]
    longest = max(wires, key=lambda a: a["delay"], default={})
    return dict(path_lut_arcs=logic.count("SLICE_LUTX"), path_carry4_arcs=logic.count("CARRY4"),
                longest_wire_ns=round(longest.get("delay", 0), 4), longest_wire_net=longest.get("net", ""))


def path_delays(folder, mhz):
    delays = {"clk-to-q": 0., "logic": 0., "routing": 0., "setup": 0.}
    for arc in critical_path(folder, mhz):
        delays[arc["type"]] += arc["delay"]
    return {name.replace("-", "_") + "_ns": round(value, 4) for name, value in delays.items()}


def refinement_seconds(log):
    """Sum annealing passes. Preserve zero for short runs and None for missing measurements."""
    times = re.findall(rb"SA placement time ([0-9.]+)s", log)
    return round(sum(map(float, times)), 3) if times else None


def router_stage_times(output):
    """Keep router and downstream conversion costs separate in fresh build comparisons."""
    packed = (output / "pack.log").read_bytes()
    conversion = re.findall(rb"Native FASM conversion in (\d+\.\d+) s\.", packed)
    return dict(refine_s=refinement_seconds((output / "best.log").read_bytes()),
                conversion_s=float(conversion[0]) if len(conversion) == 1 else None,
                readback=b"Image readback matched" in packed)


def check_cross_assembly(packed, part):
    """Require independent geometry, frame, .bit and decoded image checks."""
    for marker in ("Native and reference frames matched exactly.",
                   "Native and reference bitstreams matched outside timestamps.",
                   f"Part name and IDCODE matched {part}.", "Image readback matched"):
        if marker not in packed:
            raise RuntimeError(f"Missing {marker!r} for {part}")


def image_timings(log, part):
    """Keep older frame-only archives auditable without certifying their images."""
    result = dict(bitstream_match=False, native_writer_s=None, reference_writer_s=None)
    if "image packing in " not in log and "reference bitstreams" not in log:
        return result
    check_cross_assembly(log, part)
    for label in ("Native", "Reference"):
        matches = re.findall(label + r" image packing in (\d+\.\d+) s\.", log)
        if len(matches) != 1:
            raise ValueError(f"Expected one {label} packing time for {part}")
        result[label.lower() + "_writer_s"] = float(matches[0])
    result["bitstream_match"] = True
    return result


def audit(work):
    with (work / "results.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("No trials found")
    for design in dict.fromkeys(r["design"] for r in rows):
        runs = [r for r in rows if r["design"] == design]
        for field in ["source_sha256", "xdc_sha256"]:
            if len(set(r[field] for r in runs)) != 1:
                raise ValueError(f"Inconsistent {field} for {design}")
        trials = {int(r["trial"]) for r in runs}
        if trials != set(range(1, len(trials) + 1)):
            raise ValueError(f"Non-consecutive trials for {design}")
        summary = dict(design=design, trials=len(trials))
        for mode in ("oss", "fresh", "verified", "repeat", "compare"):
            group = [r for r in runs if r["mode"] == mode]
            expected = trials if mode in ("oss", "fresh") else {1}
            if len(group) != len(expected) or {int(r["trial"]) for r in group} != expected:
                raise ValueError(f"Missing or duplicate {mode} trial for {design}")
            summary[mode + "_s"] = median(float(r["seconds"]) for r in group)
            if mode not in ("oss", "fresh"):
                continue
            digest = None
            for r in group:
                base = work / f"{int(r['trial']) - 1}-{design}-{mode}"
                folder = base if mode == "oss" else base / "out"
                for name, key in [(design + ".v", "source_sha256"), ("pins.xdc", "xdc_sha256")]:
                    if hashlib.sha256((base / name).read_bytes()).hexdigest() != r[key]:
                        raise ValueError(f"Changed input {base / name}")
                current = hashlib.sha256((folder / "design.fasm").read_bytes()).hexdigest()
                if digest is not None and current != digest:
                    raise ValueError(f"Different implementations in {group[0]['design']} {mode}")
                digest = current
            for field in ("lut", "ff", "carry", "dsp", "bram", "mhz"):
                if len(set(r[field] for r in group)) != 1:
                    raise ValueError(f"Inconsistent {field} in {design} {mode}")
                summary[mode + "_" + field] = group[0][field]
            summary[mode + "_sites"] = placements(folder / "post_pnr.json", int(group[0]["lut"]))
            summary[mode + "_fasm_sha256"] = digest
            for key, delay in path_delays(folder, summary[mode + "_mhz"]).items():
                summary[mode + "_" + key] = delay
        check = work / f"0-{design}-compare" / "out"
        gold, routed = netlist_hashes(check)
        summary["bit_without_timestamp_sha256"] = image_hash(check)
        summary["synth_sha256"], summary["placement_input_sha256"] = gold, routed
        for name in ["0-" + design + "-verified", *(f"{i-1}-{design}-fresh" for i in trials)]:
            if image_hash(work / name / "out") != summary["bit_without_timestamp_sha256"]:
                raise ValueError(f"Different bitstream for {name}")
            if netlist_hashes(work / name / "out") != (gold, routed):
                raise ValueError(f"Different synthesis or placement input for {name}")
        log = (check / "pack.log").read_text(encoding="utf-8")
        if "Native and reference frames matched exactly." not in log or "Image readback matched" not in log:
            raise ValueError(f"Missing frame cross-check in {check}")
        report = json.loads((check / "flow.json").read_bytes())
        if report["verdict"] != "Verified" or report["reused"]:
            raise ValueError(f"Missing independent verification in {check}")
        if hashlib.sha256((check / "design.fasm").read_bytes()).hexdigest() != summary["fresh_fasm_sha256"]:
            raise ValueError(f"Cross-check used a different implementation in {check}")
        for label in ("Native", "Reference"):
            t = re.search(label + r" FASM conversion in ([0-9.]+) s\.", log)
            if t is None:
                raise ValueError(f"Missing {label} frame timing")
            summary[label.lower() + "_conversion_s"] = float(t[1])
        summary.update(image_timings(log, report["part"]))
        summary["speedup"] = round(summary["oss_s"] / summary["fresh_s"], 4)
        yield summary


def audit_area(work, area, summary):
    """Match verified area winners to the same RTL, pins, target, and seed."""
    with (work / "results.csv").open(encoding="utf-8", newline="") as f:
        inputs = {r["design"]: r for r in csv.DictReader(f) if r["mode"] == "fresh"}
    with (area / "results.csv").open(encoding="utf-8", newline="") as f:
        trials = list(csv.DictReader(f))
    if {row["design"] for row in trials} != set(inputs):
        raise ValueError("Area and Performance design sets differ")
    for ref in summary:
        name = ref["design"]
        design = inputs[name]
        performance = work / f"0-{name}-compare/out"
        info = json.loads((performance / "flow.json").read_bytes())
        selection = []
        for row in trials:
            if row["design"] != name:
                continue
            if row["mode"] != "minimum-area" or row["trial"] != "1":
                raise ValueError("Expected a single Minimum area search per design")
            if (any(row[k] != design[k] for k in ("source_sha256", "xdc_sha256"))
                    or float(row["target_mhz"]) != info["timing"]["targets"]["clock"]):
                raise ValueError(f"Mismatched source, pins or target for {name}")
            if row["selected"] == "True":
                selection.append(row)
        if len(selection) != 1 or selection[0]["verdict"] != "Verified":
            raise ValueError(f"Expected one verified area winner for {name}")
        winner = selection[0]
        base = area / f"0-{name}-minimum-area"
        folder = base / "out"
        for file, key in [(name + ".v", "source_sha256"), ("pins.xdc", "xdc_sha256")]:
            if hashlib.sha256((base / file).read_bytes()).hexdigest() != design[key]:
                raise ValueError(f"Changed input {base / file}")
        chosen = json.loads((folder / "flow.json").read_bytes())
        pack = (folder / "pack.log").read_text(encoding="utf-8")
        opt = chosen["optimization"]
        if (chosen["verdict"] != "Verified" or chosen["reused"] or chosen["implementation_reused"]
                or opt["objective"] != "minimum-area" or not opt["physical_luts"]
                or opt["selected"] != winner["mapping"] or chosen["part"] != info["part"]
                or chosen["timing"]["targets"] != info["timing"]["targets"]
                or chosen["selected_seed"] != info["selected_seed"]
                or "Native and reference frames matched exactly." not in pack
                or "Image readback matched" not in pack):
            raise ValueError(f"Unmatched or unchecked area winner for {name}")
        if ref["bitstream_match"]:
            check_cross_assembly(pack, chosen["part"])
        route = json.loads((folder / "route.report.json").read_bytes())
        util = route["utilization"]
        sites = placements(folder / "post_pnr.json", util["SLICE_LUTX"]["used"])
        clock, = route["fmax"].values()
        mhz = clock["achieved"]
        if sites != int(winner["sites"]) or abs(mhz - float(winner["mhz"])) > .011:
            raise ValueError(f"Area winner differs from routed result for {name}")
        yield dict(design=name, mapping=winner["mapping"], target_mhz=winner["target_mhz"],
                   oss_sites=ref["oss_sites"], fresh_sites=ref["fresh_sites"], area_sites=sites,
                   oss_mhz=ref["oss_mhz"], fresh_mhz=ref["fresh_mhz"], area_mhz=round(mhz, 3),
                   area_lut=util["SLICE_LUTX"]["used"], area_ff=util["SLICE_FFX"]["used"],
                   area_carry=util.get("CARRY4", {}).get("used", 0),
                   area_dsp=util.get("DSP48E1", {}).get("used", 0),
                   area_fasm_sha256=hashlib.sha256((folder / "design.fasm").read_bytes()).hexdigest())


def target_gaps(row):
    """Compute how far this implementation is from 10x time, half the sites and 2x MHz."""
    budget = int(row["oss_sites"]) // 2
    entries = int(row["fresh_lut"])
    # placements() checks for unique [A-D][56]LUT bindings. A physical
    # site can therefore account for at most two of these routed entries.
    best_sites = (entries + 1) // 2
    goal_mhz = 2 * float(row["oss_mhz"])
    fixed = sum(float(row[f"fresh_{k}_ns"]) for k in ("clk_to_q", "logic", "setup"))
    wire_budget = 1000 / goal_mhz - fixed
    seconds = float(row["oss_s"]) / 10
    return dict(design=row["design"], fresh_s=row["fresh_s"], goal_s=round(seconds, 5),
                further_speedup=round(float(row["fresh_s"]) / seconds, 4),
                sites=row["fresh_sites"], goal_sites=budget, lut_entries=entries,
                ideal_pairing_floor=best_sites, min_entries_to_remove=max(0, entries - 2 * budget),
                mhz=row["fresh_mhz"], goal_mhz=round(goal_mhz, 4),
                fixed_path_ns=round(fixed, 4), routed_ns=row["fresh_routing_ns"],
                routing_budget_ns=round(wire_budget, 4),
                time_pass=float(row["fresh_s"]) <= seconds, area_pass=int(row["fresh_sites"]) <= budget,
                frequency_pass=float(row["fresh_mhz"]) >= goal_mhz)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--area", type=Path,
                        help="audit a matching --search minimum-area --compare-frames --repetitions 1 run")
    args = parser.parse_args()
    rows = list(audit(args.work))
    with (args.work / "summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    if not all(row["bitstream_match"] for row in rows):
        print("Frame-only evidence detected. Check bitstream_match before reporting image agreement.")
    for field in ("s", "sites", "lut", "mhz"):
        ratio = geometric_mean(float(r["fresh_" + field]) / float(r["oss_" + field]) for r in rows)
        print(f"Speedup {1 / ratio:.3f}x" if field == "s" else f"Change in {field} {ratio - 1:+.2%}")

    targets = []
    for row in rows:
        folder = args.work / f"0-{row['design']}-fresh" / "out"
        targets.append({**target_gaps(row), **critical_stages(folder, row["fresh_mhz"])})
    with (args.work / "targets.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=targets[0])
        writer.writeheader()
        writer.writerows(targets)

    if args.area:
        selected = list(audit_area(args.work, args.area, rows))
        with (args.work / "area_summary.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=selected[0].keys())
            writer.writeheader()
            writer.writerows(selected)
        for mode in ("oss", "fresh"):
            for field in ("sites", "mhz"):
                ratio = geometric_mean(float(r["area_" + field]) / float(r[mode + "_" + field]) for r in selected)
                print(f"Minimum area vs {mode} change in {field} {ratio - 1:+.2%}")


if __name__ == "__main__":
    main()

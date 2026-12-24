#!/usr/bin/env python3
"""Check enabled Gowin order codes against the native CLI and offline package tables."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def table(name):
    lines = (ROOT / "lib" / name).read_text(encoding="utf8").splitlines()
    return csv.DictReader((s for s in lines if not s.startswith("#")), delimiter="\t")


LEGACY = {(r["device"], r["part"]): r["router"] for r in table("gowin_legacy.tsv")}


def cases(untimed=False):
    devices = {d["device"]: d for d in table("gowin.tsv")}
    pads = {}
    for pin in table("gowin_io.tsv"):
        pkg = pads.setdefault((pin["device"], pin["package"]), {})
        if pin["pin"] in pkg:
            raise ValueError(f"Duplicate pin {pin}")
        pkg[pin["pin"]] = pin
    for part in table("gowin_parts.tsv"):
        dev = devices[part["device"]]
        # Build capability must agree with the nine reviewed order codes.
        missing = ((part["device"] == "GW1NZ-1" and part["speed"] in ("I2", "I3"))
                   or (part["device"] == "GW2A-18" and part["part"] == "GW2A-LV18PG256EES"))
        if dev["status"] == "blocked":
            if part["build"] != "no":
                raise ValueError(f"Blocked model enabled: {part}")
            continue
        if part["build"] != ("untimed" if missing else "yes"):
            raise ValueError(f"Unexpected build capability: {part}")
        if missing != untimed:
            continue
        yield part, dev["die"], pads[part["device"], part["package"]]


def check(folder, target, die, pins):
    out = folder / "out"
    info = json.loads((out / "flow.json").read_bytes())
    untimed = target["build"] == "untimed"
    verdict = "Not fully verified" if untimed else "Verified"
    if (info["part"] != target["part"] or info["device"] != target["device"]
            or info["package"] != target["package"] or info["verdict"] != verdict
            or info["check"]["state"] != "pass" or info["formal"]["state"] != "pass"
            or any(info[k] for k in ("reused", "implementation_reused", "synthesis_reused", "verification_reused"))):
        raise ValueError("Part mismatch, unverified or reused result")
    routed = json.loads((out / "post_pnr.json").read_bytes())
    settings = routed["modules"]["top"]["settings"]
    graph = LEGACY.get((target["device"], target["part"]), target["part"])
    if settings["packer.partno"] != graph or settings["packer.chipdb"] != die:
        raise ValueError("Router selected a different part or database")
    if untimed != bool(int(settings.get("packer.untimed", "0"), 2)):
        raise ValueError("Incorrect untimed routing mode")
    if (untimed or target["speed"].startswith("A")) and settings.get("packer.speed") != target["speed"]:
        raise ValueError("Missing or incorrect standalone speed grade")
    if die == "GW1N-2":
        log = (out / "pack.log").read_text(errors="replace")
        marker = "GW1N-2 readback matched 566656 configuration bits and IDCODE for " + target["part"]
        if "GW1N-2 routing check passed for Q6/Q7 constant aliases" not in log:
            raise ValueError("Missing GW1N-2 constant route check")
        if marker not in log or settings["packer.speed"] != target["speed"]:
            raise ValueError("Missing GW1N-2 readback or speed mismatch")
    image = (out / "design.fs").read_bytes()
    if (len(image) < 1024 or not image.startswith(b"//CheckSum:")
            or hashlib.sha256(image).hexdigest() != info["sha256"]):
        raise ValueError("Missing or inconsistent bitstream")
    cst = (out / "pins.cst").read_text(encoding="utf8")
    locations = re.findall(r'^IO_LOC "([^"]+)" ([A-Z0-9]+);$', cst, re.M)
    assigned = dict(locations)
    names = {"clk", "rst"} | {f"led[{i}]" for i in range(8)}
    if target["package"] == "WLCSP16":
        names = {"clk", "rst", "led"}
    if (len(locations) != len(names) or assigned.keys() != names
            or len(set(assigned.values())) != len(names)):
        raise ValueError("Incomplete trial assignment")
    if not set(assigned.values()) <= pins.keys() or "GCLK" not in pins[assigned["clk"]]["functions"]:
        raise ValueError("Unrecognized pad or non-clock pin")
    # Inspect the clock itself. A clean router log alone can hide a fabric
    # segment between the input and the global clock network.
    nets = routed["modules"]["top"]["netnames"]
    clock = nets["clk_IBUF_I_O"]["attributes"]["ROUTING"]
    wires = clock.split(";")[::3]
    spine = any("/SPINE" in w for w in wires)
    local = any(re.search(r"/(?:[NSEW][0-9]{3}|X[0-9]{2})$", w) for w in wires)
    log = (out / "best.log").read_text(encoding="utf8", errors="replace")
    if "Warning: Hold/min time violation" in log:
        raise ValueError("Hold warning on counter route")
    fallback = any("Failed to route net 'clk_IBUF_I_O' from " in line and "using dedicated routing." in line
                   for line in log.splitlines())
    mixed_note = any("both a global spine and local fabric wires" in n for n in info["notes"])
    fabric_note = any("clock routing fell back to fabric" in n for n in info["notes"])
    if (fallback != fabric_note or fallback != (die == "GW1N-2")
            or spine == fallback or (fallback and not local)):
        raise ValueError("Unexpected clock fallback, spine or missing build warning")
    if mixed_note != (spine and local):
        raise ValueError("Clock path and mixed routing note disagree")
    if die == "GW5AT-60B" and target["package"] == "UBGA225" and assigned["clk"] != "K3":
        raise ValueError("Unexpected GW5AT-60B trial clock pin")
    report = json.loads((out / "route.report.json").read_bytes())
    usage = {entry["name"]: (entry["used"], entry["total"]) for entry in info["utilization"]}
    for name, row in report["utilization"].items():
        if not row["used"] and name not in ("LUT4", "DFF"):
            continue
        if not row["available"]:
            if name in usage:
                raise ValueError("Zero-capacity marker displayed as utilization")
            continue
        if usage.get(name) != (row["used"], row["available"]):
            raise ValueError(f"Final utilization mismatch for {name}")
    clocks = list(report["fmax"].values())
    util = report["utilization"]
    if untimed:
        timing = info["timing"]
        if (clocks or report["critical_paths"] or int(settings["timing_driven"], 2)
                or "No timing data for " + target["part"] not in log
                or timing["fmax"] is not None or timing["state"] != "not run"
                or target["part"] not in timing["source"] or not info["seeds"]
                or any(s["mhz"] is not None or "untimed" not in s["routing"] for s in info["seeds"])):
            raise ValueError("Unexpected timing result for untimed grade")
    elif len(clocks) != 1 or clocks[0]["constraint"] != 100 or clocks[0]["achieved"] < 100:
        raise ValueError(f"Unexpected timing result {clocks}")
    if util["IOB"]["used"] != len(names) or util["DFF"]["used"] != 34:
        raise ValueError("Unexpected physical resources")
    return dict(**target, die=die, io=len(names), clk=assigned["clk"],
                mhz="" if untimed else round(clocks[0]["achieved"], 3),
                lut4=util["LUT4"]["used"], alu=util["ALU"]["used"], ff=util["DFF"]["used"],
                simulation=info["check"]["state"], formal=info["formal"]["state"],
                image_sha256=info["sha256"])


def readback(out, target, die):
    """Decode an untimed image and reconstruct its fuses from the route."""
    import numpy as np
    from apycula import bslib, gowin_pack as ap

    geometry, command = {
        "GW1NZ-1": ((274, 1216), "060000000100681b"),
        "GW2A-18": ((1342, 3376), "060000000000081b"),
    }[die]
    # Apicula's CliArgs reads process arguments. Only the serial audit calls
    # this function. Do not change argv in the parallel build workers.
    original = sys.argv
    try:
        sys.argv = ["gowin_pack", "-d", die, str(out / "post_pnr.json")]
        args = ap.CliArgs()
    finally:
        sys.argv = original
    route = ap.Netlist(args)
    device = ap.create_device(args, route)
    package = device.chipdb.db.packages[target["part"]]
    if tuple(package) != (target["package"], target["device"], target["speed"]):
        raise ValueError("Order code disagrees with Apicula")
    image = ap.create_output_bitstream(args, device)
    pack = ap.Pack(args, route, device)
    pack.route()
    pack.set_const_fuses()
    pack.place()
    image.set_fuses(pack.get_fuses())
    expected = np.asarray(device.fuse_bitmap(image.main_tilemap))
    # read_bitstream also checks each frame's CRC for these two families.
    actual, header, _, extra = bslib.read_bitstream(out / "design.fs")
    if (expected.shape != geometry or extra or bytes(header[3]).hex() != command
            or not np.array_equal(expected, actual)):
        raise ValueError(f"Configuration bits, ID or geometry mismatch for {target['part']}")
    print(f"{target['part']} matched {expected.size} configuration bits and device ID")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    install = parser.add_mutually_exclusive_group(required=True)
    install.add_argument("--suite", type=Path)
    install.add_argument("--native", action="store_true", help="require the local router, graph and accelerated packer")
    parser.add_argument("--work", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stock-only", action="store_true", help="only devices supported by the stock packer")
    group.add_argument("--legacy", action="store_true", help="only recovered Apicula 0.18 package entries")
    group.add_argument("--gw1n2", action="store_true", help="only the optional GW1N-1P5C targets")
    group.add_argument("--untimed", action="store_true", help="check only the nine grades without timing data")
    parser.add_argument("--die", help="limit the run to one exact routing database name")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--audit", action="store_true", help="Recheck a saved run without executing tools")
    parser.add_argument("--match-area", action="store_true",
                        help="Also compare every counter field with the published Minimum area results")
    parser.add_argument("--readback", type=Path, metavar="GOWIN_PACK",
                        help="decode --untimed --audit images with an installed gowin-pack directory")
    parser.add_argument("--objective", choices=("performance", "minimum-area", "fast-build"), default="performance")
    parser.add_argument("--reference", type=Path, help="Compare every image with a saved stock packer CSV")
    args = parser.parse_args()
    if args.legacy and args.match_area:
        parser.error("The published Minimum area matrix predates the archived targets")
    if args.readback:
        if not (args.audit and args.untimed and __debug__):
            parser.error("--readback requires --untimed --audit and Python assertions enabled")
        if not (args.readback / "apycula/bslib.py").is_file():
            parser.error("Use the gowin-pack folder installed by scripts/build_gowin_packer.py")
        sys.path.insert(0, str(args.readback.resolve()))
    work = args.work.resolve()
    if not args.audit:
        work.mkdir(parents=True, exist_ok=False)
    jobs = [row for row in cases(args.untimed) if (not args.stock_only or row[1] != "GW1N-2")
            and (not args.legacy or (row[0]["device"], row[0]["part"]) in LEGACY)
            and (not (args.stock_only or args.match_area) or (row[0]["device"], row[0]["part"]) not in LEGACY)
            and (not args.gw1n2 or row[1] == "GW1N-2")
            and (not args.die or row[1] == args.die)]
    if args.untimed and not args.die and len(jobs) != 9:
        raise SystemExit("Expected nine untimed order codes")
    if not jobs:
        raise SystemExit("No enabled parts")

    area = {}
    if args.match_area:
        files = ("untimed_area.csv",) if args.untimed else ("area_counter.csv", "gw1n2_area.csv")
        for name in files:
            with (ROOT / "results/gowin" / name).open(encoding="utf8") as stream:
                for row in csv.DictReader(stream):
                    key = row["device"], row["part"]
                    if key in area:
                        raise ValueError(f"Duplicate reference for {key}")
                    area[key] = row
    reference = {}
    if args.reference:
        samples = list(csv.DictReader(args.reference.read_text(encoding="utf8").splitlines()))
        reference = {(s["device"], s["part"]): s["reference_image_sha256"] for s in samples}
        if (len(reference) != len(samples)
                or set(reference) != {(p["device"], p["part"]) for p, _, _ in jobs}):
            raise SystemExit("Reference matrix does not match the enabled devices and part numbers")

    def run(item):
        target, die, pins = item
        name = target["device"] + ":" + target["part"]
        folder = work / name.replace(":", "_").replace("/", "_")
        try:
            if not args.audit:
                folder.mkdir()
                env = dict(os.environ, TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder))
                if args.native:
                    env.pop("FPGAFLOW_GOWIN", None)
                    env.update(FPGAFLOW_GOWIN_NATIVE="1", FPGAFLOW_GOWIN_PACKER="optimized")
                else:
                    env.pop("FPGAFLOW_GOWIN_NATIVE", None)
                    env["FPGAFLOW_GOWIN"] = str(args.suite.resolve())
                source = (ROOT / "tests/nextpnr/gowin_small.v" if target["package"] == "WLCSP16"
                          else ROOT / "designs/counter_artix7/counter.v")
                cmd = [args.cli.resolve(), "build", source,
                       "--device", name, "--top", "counter", "--freq", "100",
                       "--objective", args.objective, "--auto-pins", "--seeds", "1", "--rebuild", "-o", "out"]
                with (folder / "build.log").open("xb") as log:
                    proc = subprocess.run(cmd, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT,
                                          timeout=600)
                    expected = 3 if args.untimed else 0
                    if proc.returncode != expected:
                        raise ValueError(f"Expected exit {expected}, got {proc.returncode}")
            result = check(folder, target, die, pins)
            if args.untimed and not args.audit:
                frames = {"GW1NZ-1": 274, "GW2A-18": 1342}[die]
                notes = json.loads((folder / "out/flow.json").read_bytes())["notes"]
                marker = f"Checked {die} device ID, {frames} frame CRCs and configuration checksum"
                if not any(marker in line for line in notes):
                    raise ValueError("Missing native bitstream validation")
            if args.readback:
                readback(folder / "out", target, die)
            selected = (folder / "out/best.log").read_text(encoding="utf8", errors="replace")
            paired = re.search(r"Paired (\d+) arithmetic sums with local registers", selected)
            if args.objective == "fast-build":
                info = json.loads((folder / "out/flow.json").read_bytes())
                if not any(n.startswith("Gowin Fast build") for n in info["notes"]):
                    raise ValueError("Expected Gowin Fast build")
            if args.objective in ("minimum-area", "fast-build"):
                if not paired or int(paired[1]) == 0:
                    raise ValueError("Expected a counter with paired arithmetic registers")
            elif paired:
                raise ValueError("Unexpected arithmetic register placement mode")
            if args.match_area and {k: str(v) for k, v in result.items()} != area.get((target["device"], target["part"])):
                raise ValueError("Counter differs from published Minimum area results")
            if reference and result["image_sha256"] != reference[target["device"], target["part"]]:
                raise ValueError("Packed image differs from reference")
            return result
        except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"Failed {name}: {exc}", file=sys.stderr, flush=True)
            return None

    report = work / "results.csv"
    if args.audit:
        found = list(csv.DictReader(report.read_text(encoding="utf8").splitlines()))
        actual = [run(job) for job in jobs]
        if None in actual or found != [{k: str(v) for k, v in row.items()} for row in actual]:
            raise SystemExit("Archive mismatch")
    else:
        passed, writer = 0, None
        with report.open("x", encoding="utf8", newline="") as stream, ThreadPoolExecutor(args.jobs) as pool:
            for row in pool.map(run, jobs):
                if row is None:
                    continue
                if writer is None:
                    writer = csv.DictWriter(stream, fieldnames=row.keys(), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
                passed += 1
                print(passed, row["device"], row["part"], flush=True)
        if passed != len(jobs):
            raise SystemExit(f"Only {passed} of {len(jobs)} passed")
    mode = "untimed" if args.untimed else "timed"
    print(f"Checked {len(jobs)} {mode} Gowin order codes")


if __name__ == "__main__":
    main()

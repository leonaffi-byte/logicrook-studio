#!/usr/bin/env python3
"""Experimental NXmap/Impulse batch build of a Verilog design with external nxpython."""
import argparse
import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

CATALOG = Path(__file__).resolve().parents[1] / "lib/synth_other.tsv"
IDENT = r"[A-Za-z_][A-Za-z_0-9]*"
MARKER = "LOGICROOK_NX_COMPLETE"
# Only names documented for setVariantName and tied to a part by NanoXplore.
VARIANTS = {"NX1H35AS": "NG-MEDIUM", "NX1H140ATSP": "NG-LARGE", "NX2H540TSC": "NG-ULTRA"}
BLOCKED = {
    "NX1H35S": "NanoXplore documents it as separate silicon from NX1H35AS, with no variant name for it",
    "NX2H300TSA": "Impulse 23.3 added ULTRA300, but its setVariantName string is not documented",
}
PAD_KEYS = {
    "location": str, "standard": str, "drive": str, "weakTermination": str,
    "slewRate": str, "termination": str, "terminationReference": str,
    "inputDelayOn": bool, "inputDelayLine": int, "outputDelayOn": bool,
    "outputDelayLine": int, "differential": bool, "turbo": bool,
}
STANDARDS = {"LVCMOS", "LVDS", "LVDS_STR", "SSTL", "HSTL"}

# Static script. All design data comes from build.json, never from code generation.
FLOW = r'''import json
import os
import sys
from nxmap import *

here = os.path.dirname(os.path.realpath(__file__))
with open(os.path.join(here, "build.json")) as stream:
    cfg = json.load(stream)
project = createProject(here)
project.setVariantName(cfg["variant"])
if project.getVariantName() != cfg["variant"]:
    sys.exit("nxpython did not select variant " + cfg["variant"])
project.setTopCellName(cfg["top"])
project.addFiles(cfg["sources"])
project.setOption("TimingDriven", "Yes")
project.addBanks(cfg["banks"])
project.addPads(cfg["pads"])
for clock in cfg["clocks"]:
    project.createClock(getPort(clock["port"]), clock["name"], clock["period_ps"])
for step in ("synthesize", "place", "route"):
    if not getattr(project, step)():
        sys.exit(step + " failed")
project.save("routed.nym")
project.reportPorts()
project.reportInstances()
project.createAnalyzer().launch({"conditions": "worstcase", "searchPathsLimit": 100})
project.generateBitstream("design.nxb")
if getErrorCount():
    sys.exit("nxpython reported errors")
print("LOGICROOK_NX_COMPLETE")
'''


def target(device):
    with CATALOG.open(encoding="utf-8", newline="") as stream:
        known = {row["device"] for row in csv.DictReader(stream, delimiter="\t")
                 if row["family"].startswith("NanoXplore ")}
    if device in BLOCKED:
        raise ValueError(f"{device} is not supported: {BLOCKED[device]}")
    if device not in known or device not in VARIANTS:
        raise ValueError(f"Select an exact device: {', '.join(VARIANTS)}")
    return VARIANTS[device]


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate constraint key {key}")
        result[key] = value
    return result


def port_bits(ports):
    bits = set()
    for name, port in ports.items():
        if not re.fullmatch(IDENT, name):
            raise ValueError(f"Unsupported port name {name}")
        offset, width = port.get("offset", 0), len(port["bits"])
        if width == 1 and not offset:
            bits.add(name)
        else:
            bits.update(f"{name}[{n}]" for n in range(offset, offset + width))
    return bits


def constraints(text, ports, variant):
    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != {"banks", "pads", "clocks"}:
        raise ValueError("Constraints need exactly the keys banks, pads and clocks")
    banks, pads, clocks = data["banks"], data["pads"], data["clocks"]
    if not isinstance(banks, dict) or not isinstance(pads, dict) or not isinstance(clocks, list):
        raise ValueError("banks and pads must be objects and clocks must be a list")
    voltages = {"1.5", "1.8", "2.5", "3.3"} | ({"1.2"} if variant == "NG-ULTRA" else set())
    for name, bank in banks.items():
        if not isinstance(bank, dict) or set(bank) != {"voltage"} or bank["voltage"] not in voltages:
            raise ValueError(f"Bank {name} needs one voltage from {sorted(voltages)}, as a string")

    # NXmap places unassigned ports at random, so every bit must be explicit.
    expected = port_bits(ports)
    if expected != set(pads):
        raise ValueError(f"Pad mismatch. Missing {sorted(expected - set(pads))}, "
                         f"extra {sorted(set(pads) - expected)}")
    sites, output = set(), {}
    for name, pad in pads.items():
        if not isinstance(pad, dict) or not {"bank", "location", "standard"} <= set(pad):
            raise ValueError(f"Pad {name} needs bank, location and standard")
        if not isinstance(pad["bank"], str) or pad["bank"] not in banks:
            raise ValueError(f"Pad {name} refers to an undeclared bank")
        settings = {key: value for key, value in pad.items() if key != "bank"}
        for key, value in settings.items():
            if key not in PAD_KEYS or type(value) is not PAD_KEYS[key]:
                raise ValueError(f"Unsupported setting {key} on pad {name}")
        site = settings["location"]
        if not re.fullmatch(r"IO[A-Z0-9_]+", site) or settings["standard"] not in STANDARDS:
            raise ValueError(f"Invalid location or standard on pad {name}")
        differential = settings.get("differential", False)
        if settings["standard"].startswith("LVDS") and not differential:
            raise ValueError(f"Pad {name} needs differential true for LVDS")
        if settings["standard"] == "LVCMOS" and differential:
            raise ValueError(f"Pad {name} cannot use differential LVCMOS")
        used = {site}
        if differential:
            if not site.endswith("P"):
                raise ValueError(f"Assign the P location for differential pad {name}")
            used.add(site[:-1] + "N")
        if sites & used:
            raise ValueError(f"Location {site} on pad {name} is already in use")
        sites |= used
        output[name] = settings

    names, clocked = set(), set()
    for clock in clocks:
        if not isinstance(clock, dict) or set(clock) != {"port", "name", "period_ps"}:
            raise ValueError("Each clock needs port, name and period_ps")
        port, name, period = clock["port"], clock["name"], clock["period_ps"]
        if not isinstance(port, str) or port not in expected or port not in ports \
                or ports[port]["direction"] != "input":
            raise ValueError("Each clock port must be a scalar input")
        if not isinstance(name, str) or not re.fullmatch(IDENT, name) or type(period) is not int or period <= 0:
            raise ValueError("Use a simple clock name and a positive whole period in ps")
        if name in names or port in clocked:
            raise ValueError(f"Duplicate clock {name}")
        names.add(name)
        clocked.add(port)
    return {"banks": banks, "pads": output, "clocks": clocks}


def tool(name):
    exe = shutil.which(name)
    if not exe:
        raise ValueError(f"Cannot find {name}. Install the tool separately or pass its executable path")
    return Path(exe).resolve()


def run(command, work, log):
    with log.open("xb") as stream:
        result = subprocess.run(command, cwd=work, stdout=stream, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"Tool exited with {result.returncode}. See {log}")


def build(args):
    variant = target(args.device)
    if not re.fullmatch(IDENT, args.top):
        raise ValueError("Use a simple Verilog top module identifier")
    if any(p.suffix.lower() != ".v" for p in args.source):
        raise ValueError("Supply standalone .v files in compilation order")
    text = args.constraints.read_text(encoding="utf-8-sig")
    contents = [p.read_bytes() for p in args.source]
    yosys = tool(args.yosys)
    nxpython = None if args.prepare_only else tool(args.nxpython)
    out = args.out.resolve()
    work = out / "work"
    out.mkdir(parents=True, exist_ok=False)
    work.mkdir()
    sources = [f"source{n}.v" for n in range(len(contents))]
    for name, content in zip(sources, contents):
        (work / name).write_bytes(content)
    command = (f"read_verilog {' '.join(sources)}; hierarchy -check -top {args.top}; "
               "proc; check -assert; write_json ports.json")
    run([yosys, "-p", command], work, out / "ports.log")
    ports = json.loads((work / "ports.json").read_bytes())["modules"][args.top]["ports"]
    config = constraints(text, ports, variant)
    config.update(variant=variant, top=args.top, sources=sources)
    (work / "build.json").write_text(json.dumps(config, indent=2) + "\n", encoding="ascii")
    (work / "build.py").write_text(FLOW, encoding="ascii")
    if nxpython is None:
        print(f"Prepared nxpython inputs for {args.device} ({variant}) in {work}. No bitstream built.")
        return
    run([nxpython, "build.py"], work, out / "nxpython.log")
    if MARKER not in (out / "nxpython.log").read_text(errors="replace").splitlines():
        raise ValueError(f"nxpython did not complete. See {out / 'nxpython.log'}")
    image = work / "design.nxb"
    if not image.is_file() or not image.stat().st_size:
        raise ValueError("nxpython did not write a nonempty design.nxb")
    shutil.copyfile(image, out / "design.nxb")
    print(f"Unverified {variant} image for {args.device} at {out / 'design.nxb'}. Review pins and timing.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", type=str.upper, required=True, help=", ".join(VARIANTS))
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--constraints", type=Path, required=True, help="JSON banks, pads and clocks")
    parser.add_argument("--out", type=Path, required=True, help="new directory")
    parser.add_argument("--nxpython", default="nxpython")
    parser.add_argument("--yosys", default="fpgaflow-synth" if shutil.which("fpgaflow-synth") else "yosys")
    parser.add_argument("--prepare-only", action="store_true", help="check ports and emit inputs without nxpython")
    try:
        build(parser.parse_args())
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"NanoXplore build failed: {exc}")


if __name__ == "__main__":
    main()

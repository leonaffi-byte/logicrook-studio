#!/usr/bin/env python3
"""Exercise every newly enabled Artix-7 I/O site and the four DSP limits.

With --inventory also compare the open data against optional independent
package and configuration reports. No programming or hardware is involved.
"""
import argparse
from collections import Counter
import csv
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
MODELS = {
    # X-Ray layout, part ID, DSP count, representative frame inventory
    "xc7a12t": ("xc7s25", 0x037C3093, 40, "cpg238"),
    "xc7a15t": ("xc7a50t", 0x0362E093, 45, "cpg236"),
    "xc7a25t": ("xc7s25", 0x037C2093, 80, "cpg238"),
    "xc7a75t": ("xc7a100t", 0x03632093, 180, "fgg484"),
}


def check_limit(folder, router, chip, part, count):
    cell = dict(type="DSP48E1", parameters={}, hide_name=0, attributes={}, connections={}, port_directions={})
    for n in (count, count + 1):
        design = dict(attributes={"top": "1"}, cells={f"u{i}": cell for i in range(n)}, ports={}, netnames={})
        status, log = invoke(folder / str(n), router, chip, part, design, ["--no-route"])
        if n == count:
            if status:
                raise ValueError(f"At capacity: {part}: {log[-360:]}")
        elif not status or f"The design needs {n} DSP48E1; {part} has {count}." not in log:
            raise ValueError(f"Over capacity: {part}: {log[-360:]}")



def check_inventory(folder, layout, grid, idcode, small):
    """Check tile names, bonded fabric, IDCODE and the set of frame addresses."""
    tiles = {line.split("\t")[0] for line in (folder / "tiles.tsv").read_text().splitlines()}
    if tiles != grid.keys():
        raise ValueError(f"Tile mismatch in {folder}")
    physical = {site for row in grid.values() for site in row["sites"]}
    reference = {}
    for line in (folder / "sites.tsv").read_text().splitlines()[1:]:
        name, kind, prohibited = line.split("\t")
        if prohibited != "0":
            raise ValueError(f"Unexpected prohibited site {name}")
        reference[name] = kind
    omitted = Counter(reference[s] for s in reference.keys() - physical)
    hard_ip = Counter(IPAD=12, OPAD=8, GTPE2_CHANNEL=4, IBUFDS_GTE2=2, GTPE2_COMMON=1, PCIE_2_1=1)
    if physical - reference.keys() or omitted != (hard_ip if small else Counter()):
        raise ValueError(f"Unexpected site coverage in {folder}")
    data = (folder / "perframe.bit").read_bytes()
    offset = data.index(b"\xaa\x99\x55\x66") + 4
    words = [x[0] for x in struct.iter_unpack(">I", data[offset:])]
    index, register, previous = 0, None, None
    ids, addresses = [], []
    while index < len(words):
        h = words[index]
        index += 1
        if h in (0xffffffff, 0x20000000):
            continue
        if h >> 29 == 1:
            register = (h >> 13) & 0x3fff
            size = h & 0x7ff
        elif h >> 29 == 2:
            size = h & 0x7ffffff
        else:
            raise ValueError(f"Unexpected packet {h:#x}")
        if index + size > len(words):
            raise ValueError("Truncated packet")
        if (h >> 27) & 3 == 2:
            if register == 12 and size == 1:
                ids.append(words[index])
            if previous == (2, 101) and register == 1 and size == 1:
                addresses.append(words[index])
        previous = (register, size)
        index += size
    config = json.loads((layout / "part.json").read_bytes())
    expected = set()
    for direction, region in config["global_clock_regions"].items():
        for row, area in region["rows"].items():
            for bus, bus_data in area["configuration_buses"].items():
                for col, c in bus_data["configuration_columns"].items():
                    kind = {"CLB_IO_CLK": 0, "BLOCK_RAM": 1, "CFG_CLB": 2}[bus]
                    base = (kind << 23) | ((direction == "bottom") << 22) | (int(row) << 17) | (int(col) << 7)
                    expected.update(range(base, base + int(c["frame_count"])))
    if set(ids) != {idcode} or set(addresses) != expected:
        raise ValueError(f"IDCODE or frame mismatch in {folder}")
    return len(expected)


def pin_design(folder, pins):
    """Every ball gets a separate constrained port, including built-in IDs like D8/T1."""
    ports, cells, names, xdc = {}, {}, {}, []
    n = len(pins)
    for i, pin in enumerate(pins):
        name = f"p{i}"
        is_input = i < n // 2
        ports[name] = dict(bits=[2 + i], direction="input" if is_input else "output")
        names[name] = dict(bits=[2 + i], hide_name=0, attributes={})
        pad, wire = [2 + i], [2 + n + i % (n // 2)]
        cells[f"buf{i}"] = dict(type="IBUF" if is_input else "OBUF", hide_name=0,
                               parameters={}, port_directions=dict(I="input", O="output"),
                               attributes={"keep": "1"}, connections=dict(I=pad if is_input else wire,
                                                                        O=wire if is_input else pad))
        xdc.append(f"set_property PACKAGE_PIN {pin} [get_ports {{{name}}}]")
        xdc.append(f"set_property IOSTANDARD LVCMOS33 [get_ports {{{name}}}]")
    (folder / "pins.xdc").write_text("\n".join(xdc) + "\n")
    return dict(attributes={"top": "1"}, ports=ports, cells=cells, netnames=names)


def invoke(folder, router, chip, part, design, flags, timeout=120):
    folder.mkdir(parents=True, exist_ok=True)
    data = dict(creator="LogicRook device validation", modules={"top": design})
    (folder / "input.json").write_text(json.dumps(data))
    cmd = [router, "--chipdb", chip, "--device", part, "--json", "input.json", *flags]
    start = time.perf_counter()
    run = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=timeout)
    (folder / "seconds.txt").write_text(str(time.perf_counter() - start), encoding="ascii")
    text = (run.stdout + run.stderr).decode("utf8", errors="replace")
    (folder / "nextpnr.log").write_text(text, encoding="utf8")
    return run.returncode, text


def check_pads(folder, router, chip, part, pads, wide=False, timeout=120, seed=1):
    folder.mkdir(parents=True)
    # Adjacent pairs minimize congestion while exercising every package
    # connection. With odd I/O counts one input drives a second output.
    balls = sorted(pads, key=lambda p: (pads[p][2], pads[p][1]))
    order = balls[1::2] + balls[::2] if len(balls) % 2 else balls[::2] + balls[1::2]
    if wide:
        order = sorted(pads)
    design = pin_design(folder, order)
    try:
        status, log = invoke(folder, router, chip, part, design,
                             ["-o", "xdc=pins.xdc", "-o", "fasm=design.fasm",
                              "-o", "delay-matrix=pads.delay", "--write", "post.json",
                              "--report", "route.report.json", "--seed", str(seed)], timeout)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Route exceeded {timeout} s on {part}. Inputs retained in {folder}") from exc
    if status or not (folder / "design.fasm").stat().st_size:
        raise ValueError(f"{part}: {log[-480:]}")
    return check_sites(folder / "post.json", part, pads, order)


def check_sites(netlist, part, pads, order):
    top = next(iter(json.loads(netlist.read_bytes())["modules"].values()))
    sites = {}
    for name, cell in top["cells"].items():
        attrs = cell["attributes"]
        if attrs.get("X_ORIG_TYPE") == "PAD":
            pin = attrs["PACKAGE_PIN"]
            if pin in sites or name != f"p{order.index(pin)}":
                raise ValueError(f"Duplicate or swapped pad {pin} on {part}")
            sites[pin] = attrs["NEXTPNR_BEL"].partition("/")[0]
    expected = {p: r[1] for p, r in pads.items()}
    if sites != expected:
        raise ValueError(f"{part} pin-to-site mismatch: {sorted(sites.items() ^ expected.items())[:5]}")
    return len(sites)


def check_wide_build(args, part, pads):
    """Run the crossing through synthesis, both packers and verification."""
    folder = args.work / part
    order = sorted(pads)
    if len(order) != 150:
        raise ValueError("Expected all 150 pins on the CSG325")
    ports = ",\n".join(("input" if i < 75 else "output") + f" p{i}" for i in range(150))
    assigns = "\n".join(f"  assign p{i+75} = p{i};" for i in range(75))
    source = f"// Trial pins only. Do not program.\nmodule crossing(\n{ports}\n);\n{assigns}\nendmodule\n"
    (folder / "crossing.v").write_text(source, encoding="ascii")
    env = dict(os.environ, FPGAFLOW_TOOLCHAIN=str(args.toolchain), FPGAFLOW_OPENXC7=str(args.openxc7),
               FPGAFLOW_OPENXC7_ROUTER="optimized", FPGAFLOW_OPENXC7_ASSEMBLER="compare",
               OPENXC7_PYTHON=sys.executable, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
    command = [args.cli.resolve(), "build", "crossing.v", "pins.xdc", "--device", part, "--top", "crossing",
               "--seeds", "1", "--rebuild", "--out", "out"]
    with (folder / "cli.log").open("wb") as file:
        subprocess.run(command, env=env, cwd=folder, stdout=file, stderr=subprocess.STDOUT,
                       check=True, timeout=240)
    out = folder / "out"
    report = json.loads((out / "flow.json").read_bytes())
    if (report["part"] != part or report["verdict"] != "Verified" or report["reused"]
            or report["formal"]["state"] != "pass" or report["check"]["state"] != "pass"):
        raise ValueError(f"Unverified crossing on {part}")
    sys.path.insert(0, str(ROOT / "scripts"))
    from benchmark_artix7 import check_cross_assembly
    check_cross_assembly((out / "pack.log").read_text(), part)
    check_sites(out / "post_pnr.json", part, pads, order)
    return report["verdict"]


def check(args):
    db = args.openxc7 / "share/nextpnr/external/prjxray-db"
    extension = args.toolchain / "xc7-router"
    router = extension / ("fpgaflow-xc7.exe" if os.name == "nt" else "fpgaflow-xc7")
    table = (ROOT / "lib/artix7.tsv").read_text(encoding="utf8").splitlines()
    for row in csv.DictReader((s for s in table if not s.startswith("#")), delimiter="\t"):
        model = row["device"].lower()
        if model not in MODELS:
            continue
        die, idcode, dsps, sample = MODELS[model]
        small = die == "xc7s25"
        base = db / ("spartan7" if small else "artix7")
        grid = json.loads((base / die / "tilegrid.json").read_bytes())
        chip = (extension / "chipdb-xc7a25t.bin" if small else
                args.openxc7 / f"share/nextpnr/himbaechel/xilinx/chipdb-{die}.bin")
        for pkg in row["packages"].lower().split(","):
            part = f"{model}{pkg}-1"
            if args.wide and part != "xc7a25tcsg325-1":
                continue
            layout = "xc7s25csga324-1" if small else f"{die}{pkg}-1"
            package = extension / f"{pkg}.csv" if small else base / layout / "package_pins.csv"
            with package.open(encoding="utf8", newline="") as stream:
                pads = {r["pin"]: [r["bank"], r["site"], r["tile"], r["pin_function"]]
                        for r in csv.DictReader(stream) if r["site"].startswith("IOB_")}
            if args.inventory:
                report = args.inventory / part / "gpio.tsv"
                reference = {r[0]: r[1:] for r in csv.reader(report.read_text().splitlines(), delimiter="\t")}
                if pads != reference:
                    raise ValueError(f"{part} pin, bank, site, tile or function mismatch")
            expected = {}
            for pin, (_, site, tile, _) in pads.items():
                t = grid[tile]
                expected[pin] = (f"X{t['grid_x']}Y{t['grid_y']}", t["sites"][site])
            if len(set(expected.values())) != len(pads):
                raise ValueError(f"Ambiguous site coordinates on {part}")
            count = check_pads(args.work / part, router, chip, part, pads, wide=args.wide)
            frames = ""
            if pkg == sample:
                check_limit(args.work / part, router, chip, part, dsps)
                if args.inventory:
                    frames = check_inventory(args.inventory / part, base / layout, grid, idcode, small)
            status = check_wide_build(args, part, pads) if args.cli else ""
            print(f"{part} routed {count} I/O pins {status}".rstrip())
            yield dict(part=part, routed_pins=count, reference_match=bool(args.inventory),
                       dsp_boundary=dsps if pkg == sample else "", frames_matched=frames,
                       idcode=f"0x{idcode:08x}" if frames else "", **({"cli": status} if args.cli else {}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--openxc7", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, help="Optional output of artix7_inventory.tcl")
    parser.add_argument("--work", type=Path, required=True, help="New directory for test artifacts")
    parser.add_argument("--wide", action="store_true",
                        help="Run the 150-pin XC7A25T cross-package stress case alone")
    parser.add_argument("--cli", type=Path, help="also verify the --wide trial from Verilog to bitstream")
    args = parser.parse_args()
    if args.cli and not args.wide:
        parser.error("--cli requires --wide")
    args.work = args.work.resolve()
    args.toolchain = args.toolchain.resolve()
    args.openxc7 = args.openxc7.resolve()
    args.work.mkdir(parents=True)
    results = list(check(args))
    expected = (1, 150) if args.wide else (13, 2375)
    if (len(results), sum(r["routed_pins"] for r in results)) != expected:
        raise ValueError("Incomplete device coverage")
    with (args.work / "results.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=results[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


if __name__ == "__main__":
    main()

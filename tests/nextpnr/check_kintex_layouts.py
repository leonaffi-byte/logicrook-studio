#!/usr/bin/env python3
"""Optional independent checks for LogicRook's derived Kintex grids.

Supply a local RapidWright standalone jar and a generated xc7-kintex folder.
The device data stays local and the temporary exports are deleted on exit.
RapidWright may download device data into its own cache.
"""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from kintex_layout import validate_layout

# The standalone jar provides Jython. Keep this export separate from the
# build so no device information from RapidWright feeds the generated files.
EXPORT = r"""
from com.xilinx.rapidwright.device import Device
from com.xilinx.rapidwright.bitstream import ConfigArray
for model in ("xc7k355t", "xc7k410t"):
    device = Device.getDevice(model)
    config = ConfigArray(device)
    with open(model + ".frames", "w") as blocks:
        for row in config.getConfigRows():
            for block in row.getBlocks():
                blocks.write("%d %d\n" % (block.getAddress(), block.getFrameCount()))
    with open(model + ".tiles", "w") as tiles:
        for y in range(device.getRows()):
            for x in range(device.getColumns()):
                t = device.getTile(y, x)
                cr = t.getClockRegion()
                b = config.getConfigBlock(t) if cr else None
                sites = ",".join("%s:%s" % (s.getName(), s.getSiteTypeEnum()) for s in (t.getSites() or []))
                tiles.write("%d\t%d\t%s\t%s\t%s\t%s\t%s\n" %
                            (x, y, t.getName(), t.getTileTypeEnum(), cr or "", sites,
                             b.getAddress() if b is not None else ""))
    with open(model + ".packages", "w") as inventory:
        for name in device.getPackages():
            pkg = device.getPackage(str(name))
            for grade in pkg.getGrades():
                inventory.write("%s%s%s\n" % (model, name, grade))
            with open(model + str(name) + ".gpio", "w") as gpio:
                for ball in pkg.getPackagePinMap().keySet():
                    s = pkg.getSiteFromPackagePin(ball)
                    if s is not None and str(s).startswith("IOB_X"):
                        gpio.write("%s\t%s\t%s\n" % (ball, s.getName(), s.getTile().getName()))
"""


def verify(folder, data, model, size):
    grid = json.loads((folder / model / "tilegrid.json").read_bytes())
    parts = {p.parent.name for p in folder.glob(model + "*/part.json")}
    if not parts or parts != set((data / (model + ".packages")).read_text().splitlines()):
        raise ValueError(f"Package or grade inventory differs on {model}")
    part = json.loads((folder / min(parts) / "part.json").read_bytes())
    addresses = validate_layout(part, grid, size)
    rows = (data / (model + ".frames")).read_text().splitlines()
    reference = {int(k): int(v) for k, v in (line.split()[:2] for line in rows)}
    if addresses != reference or len(rows) != len(reference):
        raise ValueError(f"Different configuration columns on {model}")
    checked = omitted = sites = 0
    differences = []
    tiles = set()
    with (data / (model + ".tiles")).open() as stream:
        for line in stream:
            x, y, tile, kind, cr, entries, addr = line.rstrip("\n").split("\t")
            t = grid[tile]
            # RapidWright leaves the spanning clock tiles without a region.
            # X-Ray omits it on many interface and empty tiles instead.
            region = t.get("clock_region", cr)
            if not cr and kind in {"CLK_HROW_TOP_R", "CLK_HROW_BOT_R", "CLK_PMV2"}:
                region = ""
            if (tile in tiles or (int(x), int(y), kind) != (t["grid_x"], t["grid_y"], t["type"])
                    or region != cr):
                raise ValueError(f"Tile mismatch on {model} at {tile}")
            tiles.add(tile)
            expected = dict(pair.split(":") for pair in entries.split(",") if pair)
            if not t["sites"].items() <= expected.items():
                raise ValueError(f"Site mismatch on {model} at {tile}")
            sites += len(t["sites"])
            omitted += len(expected) - len(t["sites"])
            if addr and "CLB_IO_CLK" in t["bits"]:
                checked += 1
                delta = int(t["bits"]["CLB_IO_CLK"]["baseaddr"], 16) - int(addr)
                if delta:
                    differences.append((kind, delta))
    if tiles != grid.keys():
        raise ValueError(f"Incomplete tile inventory on {model}")
    # These three composite blocks have the same one-column interpretation
    # differences on the unmodified K480T and K325T X-Ray grids.
    expected = [("CFG_CENTER_MID", 128), ("MONITOR_BOT_FUJI2", 128), ("PCIE_BOT", -128)]
    if sorted(differences) != expected:
        raise ValueError(f"Unexpected frame differences on {model}: {differences[:10]}")
    pins = {}
    for code in sorted(parts):
        package = code.split("-")[0]
        if json.loads((folder / code / "part.json").read_bytes()) != part:
            raise ValueError(f"Inconsistent configuration for {code}")
        with (folder / code / "package_pins.csv").open(newline="") as stream:
            contact = [(r["pin"], r["site"], r["tile"]) for r in csv.DictReader(stream)]
        if package not in pins:
            ref = (data / (package + ".gpio")).read_text().splitlines()
            pins[package] = sorted(tuple(line.split("\t")) for line in ref)
        if not contact or sorted(contact) != pins[package]:
            raise ValueError(f"Package mismatch for {code}")
    print(f"{model}  {len(tiles)} tiles, {sites} sites, {omitted} unmodeled sites, "
          f"{sum(map(len, pins.values()))} user I/O pins, {len(parts)} part numbers, "
          f"{len(addresses)} columns, {sum(addresses.values())} frames, "
          f"{len(differences)} known differences among {checked} tile addresses")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path, help="installed xc7-kintex folder")
    parser.add_argument("--java", default="java")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        subprocess.run([args.java, "-Xmx6g", "-Djava.awt.headless=true", "-jar",
                        args.jar.resolve(strict=True), "-c", EXPORT], cwd=scratch, check=True)
        for model, size in [("xc7k355t", 112414688), ("xc7k410t", 127023328)]:
            verify(args.database / "kintex7", Path(scratch), model, size)


if __name__ == "__main__":
    main()

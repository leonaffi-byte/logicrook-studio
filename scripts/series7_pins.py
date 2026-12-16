"""Restore bonded I/O sites omitted from the pinned 7-series package tables."""
import csv
import json
import shutil
from pathlib import Path

import artix7_io

DIES = {"xc7s100": "spartan7", "xc7z045": "zynq7"}
MODELS = {"spartan7": ("xc7s75", "xc7s100"), "zynq7": ("xc7z035", "xc7z045")}


def read_pins(path):
    with path.open(encoding="ascii", newline="") as stream:
        return list(csv.DictReader(stream))


def zynq_bank9(db, grid):
    """Restore only the six bonded IOB pairs on the shared Z035/Z045 fabric."""
    interface = {tile["grid_y"]: tile for tile in grid.values() if tile["grid_x"] == 1}
    # The Z035 package identifies all 12 pads, including the pair polarity.
    rows = read_pins(db / "xc7z035ffg900-1/package_pins.csv")
    pairs = {}
    for row in rows:
        if row["bank"] == "9" and row["site"].startswith("IOB_"):
            pairs.setdefault(row["tile"], {})[row["site"]] = row["pin_function"]
    if len(pairs) != 6:
        raise ValueError("Unexpected Zynq bank 9 bond")
    for name, functions in pairs.items():
        y = int(name.split("Y")[1])
        tile = grid[name]
        io = interface[tile["grid_y"]]
        # The IOB pair shares the bus, offset and word span with the adjacent
        # I/O interface. Verify that arrangement against the next bank.
        donor = grid[f"LIOB33_X0Y{y + 50}"]
        ref = interface[donor["grid_y"]]
        if (tile["type"] != "NULL" or tile["sites"] or tile["bits"]
                or io["type"] != ref["type"] or not io["type"].startswith("LIOI3")
                or donor["type"] != "LIOB33" or donor["bits"] != ref["bits"]
                or io["bits"]["CLB_IO_CLK"] != dict(ref["bits"]["CLB_IO_CLK"], baseaddr="0x004A0000")):
            raise ValueError(f"Unexpected bank 9 tile or configuration at {name}")
        sites = {f"IOB_X0Y{n}": donor["sites"][f"IOB_X0Y{n + 50}"] for n in (y, y + 1)}
        if functions.keys() != sites.keys():
            raise ValueError(f"Unexpected I/O sites at {name}")
        tile.update(type="LIOB33", sites=sites, pin_functions=functions, bits=io["bits"])


def complete_package(file, contacts, sites, first_bank):
    rows = read_pins(file)
    by_pin = {row["pin"]: row for row in rows}
    if len(rows) != len(by_pin):
        raise ValueError(f"Duplicate package pin in {file}")
    for pin, (bank, offset) in sorted(contacts.items()):
        right = int(bank) >= 33
        # The right-hand Zynq banks start four regions above the origin.
        y = (int(bank) - first_bank - 20 * right) * 50 + int(offset)
        site = f"IOB_X{int(right)}Y{y}"
        tile, function = sites[site]
        if not function.endswith("_" + bank):
            raise ValueError(f"Bank mismatch at {pin} on {file}")
        row = dict(pin=pin, bank=bank, site=site, tile=tile, pin_function=function)
        if pin in by_pin:
            if any(by_pin[pin][key] != row[key] for key in ("bank", "site", "tile")):
                raise ValueError(f"Existing assignment differs at {pin} on {file}")
        else:
            rows.append(row)
    mapped = [r for r in rows if r["site"].startswith("IOB_")]
    if len(mapped) != len(contacts) or len({r["site"] for r in mapped}) != len(contacts):
        raise ValueError(f"Unexpected user I/O count in {file}")
    with file.open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate(target: Path, xray: Path, raw: bytes):
    maps = artix7_io.io_maps(raw, with_position=True, models=r"xc7(?:s\d+|z\d+s?)")
    for die, family in DIES.items():
        db = target / family
        db.mkdir(parents=True)
        for item in (xray / family).iterdir():
            if item.is_file():
                shutil.copyfile(item, db / item.name)
            elif item.name in {"mapping", "timings"} or item.name.startswith(MODELS[family]):
                shutil.copytree(item, db / item.name)
        path = db / die / "tilegrid.json"
        grid = json.loads(path.read_bytes())
        if family == "zynq7":
            zynq_bank9(db, grid)
            path.write_text(json.dumps(grid, sort_keys=True), encoding="ascii")
        sites = {s: (n, t["pin_functions"][s]) for n, t in grid.items()
                 for s in t["sites"] if s.startswith("IOB_")}
        for model in MODELS[family]:
            for file in db.glob(model + "*/package_pins.csv"):
                pkg = file.parent.name[len(model):].split("-")[0].upper()
                contacts = maps[model.upper(), pkg]
                if contacts != maps[die.upper(), pkg]:
                    raise ValueError(f"Different bond on {model} and {die} for {pkg}")
                complete_package(file, contacts, sites, 13 if family == "spartan7" else 9)

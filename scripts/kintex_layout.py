"""Generate experimental XC7K355T/410T databases from Project Combine and X-Ray.

The input revisions are pinned by build_series7_databases.py and artix7_io.
Each device has a distinct grid, package inventory and frame layout. See
results/series7 for the independent geometry checks and remaining limitations.
"""
import csv
import hashlib
import json
import re
import shutil

import artix7_io

MODELS = ("xc7k355t", "xc7k410t")


def shorter_grid(source):
    """K355T keeps the central six regions of the K480T column pattern."""
    new = {}
    per_bank = {
        50: "SLICE TIEOFF IOB IDELAY ILOGIC OLOGIC",
        30: "IPAD", 20: "DSP48 RAMB18", 12: "BUFHCE", 10: "RAMB36", 8: "OPAD",
        4: "IN_FIFO OUT_FIFO PHASER_IN_PHY PHASER_OUT_PHY GTXE2_CHANNEL BUFIO BUFR",
        2: "IBUFDS_GTE2 BUFMRCE",
        1: "MMCME2_ADV PLLE2_ADV PHY_CONTROL PHASER_REF GTXE2_COMMON IDELAYCTRL",
    }
    height = {kind: n for n, group in per_bank.items() for kind in group.split()}

    def rename(site):
        kind, coords = site.split("_X")
        x, y = coords.split("Y")
        return f"{kind}_X{x}Y{int(y) - height.get(kind, 0)}"

    for name, tile in source.items():
        y = tile["grid_y"]
        if y == 0 or y == 416:
            out_y = 0 if y == 0 else 312
        elif 52 < y < 364:
            out_y = y - 52
        else:
            continue
        data = dict(tile, grid_y=out_y)
        prefix, suffix = name.rsplit("Y", 1)
        # Resource tile coordinates count logic rows. Grid coordinates
        # include the horizontal clock row and the inter-region break.
        if tile["type"] in ("B_TERM_INT", "T_TERM_INT"):
            # The K355T lacks top and bottom U-turns. Keep the terminal
            # tiles in the geometry but never import K480T wrap wires.
            data["type"] += "_NOUTURN"
            prefix = prefix.replace("_X", "_NOUTURN_X")
        out_suffix = 312 - out_y if int(suffix) == 416 - y else int(suffix) - 50
        key = f"{prefix}Y{out_suffix}"
        if "clock_region" in tile:
            x, region = tile["clock_region"].split("Y")
            data["clock_region"] = f"{x}Y{int(region) - 1}"
        for field in ("sites", "pin_functions"):
            data[field] = {rename(site): value for site, value in tile[field].items()}
        data["prohibited_sites"] = [rename(site) for site in tile["prohibited_sites"]]
        if key in new:
            raise ValueError(f"Overlapping tile {key}")
        new[key] = data
    return new


def columns(raw, n):
    chip = re.search(r"^chip CHIP" + str(n) + r" \{\n(.*?)^\}", raw, re.M | re.S)[1]
    kinds = re.findall(r"^\t\t(\w+)(?: \+ gt)?(?: \{[^}]+\})?, // X(\d+)", chip, re.M)
    if [int(i) for kind, i in kinds] != list(range(len(kinds))):
        raise ValueError("Missing columns")
    breaks = re.search(r"cols_vbrk ([^;]+);", chip)[1]
    return [k for k, i in kinds], {int(v) for v in re.findall(r"X(\d+)", breaks)}


def column_spans(kinds, breaks):
    """Physical grid columns for each Kintex logic column."""
    pos = 0
    for i, kind in enumerate(kinds):
        if i in breaks:
            pos += 1
        width = {"clbll": 2, "clblm": 2, "io": 5, "cmt": 4}.get(kind, 3)
        yield range(pos, pos + width)
        pos += width


def wider_grid(source, raw):
    # The clock and configuration rows, both edges, and the PCIe/GTX
    # cutouts match the K325T. Only regular columns differ in between.
    orig, old_breaks = columns(raw, 9)
    cols, breaks = columns(raw, 10)
    old = list(column_spans(orig, old_breaks))
    new = list(column_spans(cols, breaks))
    by_x = [[] for _ in range(old[-1].stop)]
    for name, tile in source.items():
        by_x[tile["grid_x"]].append((name, tile))
    result = {}

    def transfer(x, u, dx, bram, delta, side):
        for name, tile in by_x[u]:
            ty, pos = name.split("_X")
            v, y = pos.split("Y")
            key = f"{ty}_X{x if int(v) == u else int(v) + dx}Y{y}"
            data = dict(tile, grid_x=x)
            if side is not None and "clock_region" in data:
                data["clock_region"] = f"X{side}Y" + data["clock_region"].split("Y")[1]
            bits = {}
            for bus, field in tile["bits"].items():
                address = int(field["baseaddr"], 16)
                address += (bram if bus == "BLOCK_RAM" else dx) << 7
                bits[bus] = dict(field, baseaddr=f"0x{address:08X}")
            data["bits"] = bits

            def site(s):
                kind, coords = s.split("_X")
                a, b = coords.split("Y")
                return f"{kind}_X{int(a) + delta.get(kind, 0)}Y{b}"

            for field in ("sites", "pin_functions"):
                data[field] = {site(k): val for k, val in tile[field].items()}
            data["prohibited_sites"] = [site(s) for s in tile["prohibited_sites"]]
            if key in result:
                raise ValueError(f"Overlapping tile {key}")
            result[key] = data

    for i, kind in enumerate(cols):
        if i < 38:
            j = i
        elif i >= 98:
            j = i - 28
        else:
            j = next(n for n in range(14, 76) if not (18 <= n <= 24) and n % 2 == i % 2 and orig[n] == kind)
        if orig[j] != kind:
            raise ValueError(f"Unexpected layout at column {i}")
        if i in breaks:
            transfer(new[i].start - 1, old[j if i >= 98 else 38].start - 1, 0, 0, {}, None)
        bram = cols[:i].count("bram") - orig[:j].count("bram")
        dsp = cols[:i].count("dsp") - orig[:j].count("dsp")
        clb = sum(cols[:i].count(k) - orig[:j].count(k) for k in ("clbll", "clblm"))
        delta = {"SLICE": 2 * clb, "DSP48": dsp, "TIEOFF": i - j + dsp,
                 "RAMB18": bram, "RAMB36": bram}
        side = int(i > cols.index("clk")) if 38 <= i < 98 and kind != "clk" else None
        for x, u in zip(new[i], old[j]):
            transfer(x, u, i - j, bram, delta, side)
    return result


def order_codes(raw, model):
    data = re.search(r"^device " + model + r" \{\n(.*?)^\}", raw.decode(), re.M | re.S)[1]
    return re.findall(r"combo (\w+) -(\w+);", data)


def pins_for(grid, contacts):
    pads = {site: (name, tile["pin_functions"].get(site))
            for name, tile in grid.items() for site in tile["sites"] if site.startswith("IOB_")}
    rows = []
    for pin, (bank, offset) in sorted(contacts.items()):
        side = int(bank) >= 32
        y = (int(bank) - (32 if side else 12)) * 50 + int(offset)
        site = f"IOB_X{int(side)}Y{y}"
        tile, fn = pads[site]
        if not fn or not fn.endswith("_" + bank):
            raise ValueError(f"Unconfirmed pin {pin} at {site}, bank {bank}: {fn}")
        rows.append((pin, bank, site, tile, fn))
    return rows


def encode_yaml(part):
    out = ["!<xilinx/xc7series/part>", f"idcode: {part['idcode']:#x}", "global_clock_regions:"]
    for side in ("top", "bottom"):
        out += [f"  {side}: !<xilinx/xc7series/global_clock_region>", "    rows:"]
        for r, row in part["global_clock_regions"][side]["rows"].items():
            out += [f"      {r}: !<xilinx/xc7series/row>", "        configuration_buses:"]
            for bus in ("CLB_IO_CLK", "BLOCK_RAM"):
                out += [f"          {bus}: !<xilinx/xc7series/configuration_bus>",
                        "            configuration_columns:"]
                columns = row["configuration_buses"][bus]["configuration_columns"]
                for c in range(len(columns)):
                    out += [f"              {c}: !<xilinx/xc7series/configuration_column>",
                            f"                frame_count: {columns[str(c)]['frame_count']}"]
    return "\n".join(out) + "\n"


def emit(target, model, grid, part, raw):
    fabric = target / model
    fabric.mkdir()
    (fabric / "tilegrid.json").write_text(json.dumps(grid, sort_keys=True), encoding="ascii")
    maps = artix7_io.io_maps(raw, with_position=True, models=r"xc7k\d+t")
    packages = {}
    for package, grade in order_codes(raw, model):
        code = f"{model}{package}-{grade}"
        d = target / code
        d.mkdir()
        if package not in packages:
            packages[package] = pins_for(grid, maps[model.upper(), package.upper()])
        with (d / "package_pins.csv").open("w", newline="", encoding="ascii") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(("pin", "bank", "site", "tile", "pin_function"))
            writer.writerows(packages[package])
        (d / "part.json").write_text(json.dumps(part, sort_keys=True, indent=4) + "\n", encoding="ascii")
        (d / "part.yaml").write_bytes(encode_yaml(part).encode("ascii"))
    return packages


def part355(parent):
    # Frame addresses are relative to the central clock row. The outer
    # region omitted on each side therefore needs no offset translation.
    return {"idcode": 0x03747093,
            "iobanks": {"0": "X1Y182", **{str(i + 12): f"X1Y{26 + i * 52}" for i in range(6)}},
            "global_clock_regions": {s: {"rows": {k: v for k, v in h["rows"].items() if int(k) < 3}}
                                    for s, h in parent["global_clock_regions"].items()}}


def part410(parent, raw):
    # Build CLB and BRAM frame columns from the 410T fabric. The 325T
    # and 410T have the same GTX cutout over the rightmost BRAM.
    kinds, _ = columns(raw, 10)
    sizes = {"io": 42, "clk": 30, "cfg": 30, "cmt": 30, "gt": 32, "bram": 28,
             "dsp": 28, "clbll": 36, "clblm": 36}
    regions = {}
    for side, base in parent["global_clock_regions"].items():
        row = kinds if side == "bottom" else kinds[:117] + ["gt"]
        buses = {"CLB_IO_CLK": [sizes[kind] for kind in row], "BLOCK_RAM": [128] * row.count("bram")}
        configs = {k: {"configuration_columns": {str(j): {"frame_count": count}
                                                 for j, count in enumerate(counts)}}
                   for k, counts in buses.items()}
        regions[side] = {"rows": {k: {"configuration_buses": configs} for k in base["rows"]}}
    return {"idcode": 0x03656093, "global_clock_regions": regions,
            "iobanks": {"0": "X1Y182", **{str(i + 12): f"X1Y{26 + i * 52}" for i in range(7)},
                        **{str(i + 32): f"X310Y{26 + i * 52}" for i in range(3)}}}


def validate_layout(part, grid, size):
    addresses = {}
    for side, half in part["global_clock_regions"].items():
        for idx, row in half["rows"].items():
            for name, bus in row["configuration_buses"].items():
                high = ((name == "BLOCK_RAM") << 23) | ((side == "bottom") << 22) | (int(idx) << 17)
                for n, col in bus["configuration_columns"].items():
                    addresses[high | (int(n) << 7)] = col["frame_count"]
    # 101 words per configuration frame and two padding frames per row/bus.
    rows = sum(len(h["rows"]) for h in part["global_clock_regions"].values())
    if (sum(addresses.values()) + 4 * rows) * 101 * 32 + 18656 != size:
        raise ValueError("Unexpected 7-series configuration length")
    for tile_name, tile in grid.items():
        for kind, block in tile["bits"].items():
            addr = int(block["baseaddr"], 16)
            if (addr not in addresses or block["frames"] > addresses[addr]
                    or bool(addr & (1 << 23)) != (kind == "BLOCK_RAM")):
                raise ValueError(f"Invalid frame address for {tile_name}: {block}")
    return addresses


def expand_connections(folder):
    # The 410T introduces BRAM_R/CLB and CLBLM_R/DSP_L neighbors absent
    # from the 325T. Fill only missing tile-type/delta pairs from the 480T.
    def read(die):
        data = json.loads((folder / die / "tileconn.json").read_bytes())
        return {(tuple(c["tile_types"]), tuple(c["grid_deltas"])): c for c in data}

    graph = read("xc7k325t")
    for key, item in read("xc7k480t").items():
        graph.setdefault(key, item)
    return list(graph.values())


def write_mapping(target, raw):
    devices, parts = [], []
    for model in MODELS:
        devices.extend((f'"{model}":', f'  fabric: "{model}"'))
        for pkg, grade in order_codes(raw, model):
            parts.extend((f"{model}{pkg}-{grade}:", f"  device: {model}", f"  package: {pkg}",
                          f"  speedgrade: '{grade}'"))
    directory = target / "mapping"
    directory.mkdir(exist_ok=True)
    for filename, rows in [("devices.yaml", devices), ("parts.yaml", parts)]:
        (directory / filename).write_bytes(("\n".join(rows) + "\n").encode("ascii"))


def generate(target, xray, raw):
    """Write a separate kintex7 root, leaving the upstream sources unchanged."""
    if hashlib.sha256(raw).hexdigest() != artix7_io.SHA:
        raise ValueError("Expected the pinned Project Combine virtex7 database")
    text = raw.decode("utf8")
    if (columns(text, 8) != columns(text, 11)
            or "no_tb_uturn;" not in text.split("chip CHIP8 {")[1].split("\n}")[0]):
        raise ValueError("Unexpected K355T column layout")
    target.mkdir(parents=True)
    write_mapping(target, raw)
    for item in xray.iterdir():
        if item.is_file():
            shutil.copyfile(item, target / item.name)
    for side in ("B", "T"):
        ty = f"{side}_TERM_INT_NOUTURN"
        tile = dict(tile_type=ty, sites=[], pips={}, wires={})
        (target / f"tile_type_{ty}.json").write_text(json.dumps(tile), encoding="ascii")

    def read(name):
        return json.loads((xray / name).read_bytes())

    def write(model, grid, part, size):
        match = re.search(r"^device_data " + model + r" \{\s+IDCODE:D0 = 0b([01]{32});", text, re.M)
        if not match or int(match[1], 2) != part["idcode"]:
            raise ValueError(f"Unexpected IDCODE for {model}")
        validate_layout(part, grid, size)
        emit(target, model, grid, part, raw)

    write("xc7k355t", shorter_grid(read("xc7k480t/tilegrid.json")),
          part355(read("xc7k480tffg901-1/part.json")), 112414688)
    shutil.copyfile(xray / "xc7k480t/tileconn.json", target / "xc7k355t/tileconn.json")
    write("xc7k410t", wider_grid(read("xc7k325t/tilegrid.json"), text),
          part410(read("xc7k325tffg900-2/part.json"), text), 127023328)
    (target / "xc7k410t/tileconn.json").write_text(json.dumps(expand_connections(xray)), encoding="ascii")

#!/usr/bin/env python3
"""Import the Project Combine XPLA3 text database (0BSD) for open_xpla.py.

Usage: open_xpla_tables.py databases/xpla3.txt REVISION

The dump prints fuse sets most significant bit first. All strings stored here
are in fuse index order, which is also the order used in a JEDEC file.
"""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

LIB = Path(__file__).resolve().parents[1] / "lib"


def parse(text):
    root, stack, field = {}, [], None
    here = root
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line == "}":
            here = stack.pop()
        elif line.endswith("{"):
            stack.append(here)
            here = here.setdefault(line[:-1].strip(), {})
        elif m := re.fullmatch(r"(\S+):((?: R\d+\.F\d+\.B\d+)+)(?: inv ([01]+))?", line):
            width = len(m[2].split())
            field = here[m[1]] = {"width": width}
            if m[3]:
                if len(m[3]) != width or len(set(m[3])) != 1:
                    raise ValueError(f"line {number}: unexpected inversion")
                field["invert"] = int(m[3][0])
            else:
                field["values"] = {}
        elif m := re.fullmatch(r"([01]+): (\S+)", line):
            if len(m[1]) != field["width"] or m[2] in field["values"]:
                raise ValueError(f"line {number}: bad field value")
            field["values"][m[2]] = m[1][::-1]
        elif m := re.fullmatch(r"(\S+)\[(\d+)\],", line):
            here.setdefault("order", []).append([m[1], int(m[2])])
        elif re.fullmatch(r"\S+\s+: .+", line):
            continue  # speed grade delays: open_cpld_timing_tables.py reads them
        elif line.endswith(";"):
            key, _, value = line[:-1].partition(" = ") if " = " in line else line[:-1].partition(" ")
            if key in ("speed", "block_col"):
                here.setdefault(key, []).append(value)
            else:
                here[key] = value
        else:
            raise ValueError(f"line {number}: cannot parse {line!r}")
    if stack:
        raise ValueError("unterminated block")
    return root


def site(name):
    """C0B1MC2 to 1_2, keeping a MC_ or IOB_ prefix."""
    return re.sub(r"C0B(\d+)MC(\d+)", r"\1_\2", name)


def convert(text, revision):
    root = parse(text)
    chips, bonds, speeds, devices = {}, {}, {}, {}
    for name, c in root.items():
        if name.startswith("chip "):
            imux = []
            for i in range(40):
                field = c["bstile IMUX_BITS"][f"IM[{i}].MUX"]
                if field["width"] != int(c["imux_width"]):
                    raise ValueError("input multiplexer width")
                imux.append({site(k): v for k, v in field["values"].items()})
            order = c["jedtile GLOBAL_BITS"]["order"]
            used = {n for n, _ in order}
            chips[name.split()[1]] = {
                "idcode": c["idcode_part"], "rows": int(c["block_rows"]), "columns": len(c["block_col"]),
                "width": int(c["imux_width"]), "imux": imux,
                "io_mcs": [int(x) for x in re.findall(r"MC(\d+)", c["io_mcs"])],
                "jtag": {k.split()[1]: site(v) for k, v in c.items() if k.startswith("io_special ")},
                "globals": {k: v for k, v in c["bstile GLOBAL_BITS"].items() if k in used}, "order": order}
        elif name.startswith("bond "):
            bonds[name.split()[1]] = {k[4:]: site(v) for k, v in root[name].items() if k.startswith("pin ")}
    # Speed grades have no names inside a device record; the dump names them in comments.
    for comment, _ in re.findall(r"^// (.*)\nspeed (\S+) \{", text, re.M):
        for item in comment.split():
            device, _, grade = item.partition("--")
            speeds.setdefault(device, []).append(int(grade))
    for name, d in root.items():
        if name.startswith("device "):
            code = name.split()[1]
            devices[code.upper()] = {"chip": d["chip"], "speeds": sorted(speeds[code]),
                                     "packages": {k[5:].upper(): v for k, v in d.items() if k.startswith("bond ")}}
    return {"source": "https://github.com/prjunnamed/prjcombine databases/xpla3.txt",
            "revision": revision, "license": "0BSD",
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "chips": chips, "bonds": bonds, "devices": devices,
            "tiles": {"MC": root["bstile MC_BITS"], "FB": root["bstile BLOCK_BITS"]},
            "orders": {k: root["jedtile " + k]["order"] for k in ("MC_BITS_IOB", "MC_BITS_BURIED", "BLOCK_BITS")}}


def main():
    text = Path(sys.argv[1]).read_bytes().decode().replace("\r\n", "\n")
    db = convert(text, sys.argv[2])
    raw = json.dumps(db, sort_keys=True, separators=(",", ":")).encode()
    (LIB / "open_xpla.json.gz").write_bytes(gzip.compress(raw, 9, mtime=0))
    with (LIB / "open_xpla.tsv").open("w", newline="") as stream:
        out = csv.writer(stream, delimiter="\t", lineterminator="\n")
        out.writerow(["family", "device", "part", "package", "macrocells", "ios", "inputs", "speeds"])
        for device, d in db["devices"].items():
            chip = db["chips"][d["chip"]]
            for package, bond in sorted(d["packages"].items()):
                uses = list(db["bonds"][bond].values())
                ios = sum(u.startswith("IOB_") and u[4:] not in chip["jtag"].values() for u in uses)
                out.writerow(["XPLA3", device, f"{device}-{package}", package, 32 * chip["rows"] * chip["columns"],
                              ios, sum(u.startswith("GCLK") for u in uses), ",".join(map(str, d["speeds"]))])


if __name__ == "__main__":
    main()

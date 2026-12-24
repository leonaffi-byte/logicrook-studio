#!/usr/bin/env python3
"""Import the Project Combine XC9500, XC9500XL and XC9500XV text databases (0BSD) for open_pld.py.

Usage: open_pld_tables.py DATABASES_DIR REVISION
"""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

LIB = Path(__file__).resolve().parents[1] / "lib"
# XC9500XL first: its rows keep the place they had before the other families were added.
FAMILIES = ("XC9500XL", "XC9500", "XC9500XV")


def parse(text):
    """Nested {name: {...}} blocks and tiles, in the upstream text dump format."""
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
            places = re.findall(r"R(\d+)\.F(\d+)\.B(\d+)", m[2])
            # The rectangle is a function block, and only input buffer fuses use any but the first.
            whole = "IBUF_UIM_ENABLE" in m[1]
            if not whole and any(r != "0" for r, _, _ in places):
                raise ValueError(f"line {number}: unexpected rectangle")
            field = here[m[1]] = {"bits": [[int(x) for x in (p if whole else p[1:])] for p in places]}
            if m[3]:
                if len(m[3]) != len(places) or len(set(m[3])) != 1:
                    raise ValueError(f"line {number}: unexpected inversion")
                field["inv"] = int(m[3][0])
            else:
                field["values"] = {}
        elif m := re.fullmatch(r"([01]+): (\S+)", line):
            if len(m[1]) != len(field["bits"]) or m[2] in field["values"]:
                raise ValueError(f"line {number}: bad field value")
            field["values"][m[2]] = m[1]
        elif re.fullmatch(r"\S+\s+: .+", line):
            continue  # speed grade delays: open_cpld_timing_tables.py reads them
        elif line.endswith(";"):
            key, _, value = line[:-1].partition(" = ") if " = " in line else line[:-1].partition(" ")
            if key == "speed":
                here.setdefault("speeds", []).append(value)
            else:
                here[key] = value
        else:
            raise ValueError(f"line {number}: cannot parse {line!r}")
    if stack:
        raise ValueError("unterminated block")
    return root


def pad(name):
    m = re.fullmatch(r"(?:IOB_)?C0B(\d+)MC(\d+)", name)
    return [int(m[1]), int(m[2])] if m else None


def source_name(name):
    if m := re.fullmatch(r"(MC|IOB)_C0B(\d+)MC(\d+)", name):
        return f"{m[1]}_{m[2]}_{m[3]}"
    if name in ("NONE", "UIM") or re.fullmatch(r"FBK_MC\d+", name):
        return name
    raise ValueError(name)


def convert(text, erased):
    root = parse(text)
    chips = {}
    for name, c in root.items():
        if not name.startswith("chip "):
            continue
        muxes = c["bstile IMUX_BITS"]
        imux = [muxes[f"IM[{i}].MUX"] for i in range(len(muxes))]
        chip = chips[name.split()[1]] = {
            "idcode": c["idcode"], "blocks": int(c["blocks"]), "banks": int(c["banks"]),
            "imux": [{"bits": f["bits"], "values": {source_name(k): v for k, v in f["values"].items()}}
                     for f in imux],
            "ios": [pad(k[3:]) for k in c if k.startswith("io C0")],
            "gclk": [pad(c[f"io_special GCLK{i}"]) for i in range(3)],
            "goe": [pad(c[f"io_special GOE{i}"]) for i in range(4) if f"io_special GOE{i}" in c],
            "gsr": pad(c["io_special GSR"]),
        }
        buffers = {}
        for key, f in c.get("bstile UIM_IBUF_BITS", {}).items():
            m = re.fullmatch(r"FB\[B(\d+)\]\.MC\[MC(\d+)\]\.IBUF_UIM_ENABLE\.[01]", key)
            if f["inv"] != erased:
                raise ValueError("unexpected input buffer polarity")
            buffers.setdefault(f"{m[1]}_{m[2]}", []).extend(f["bits"])
        if buffers:
            if set(buffers) != {f"{a}_{b}" for a, b in chip["ios"]} or any(len(b) != 2 for b in buffers.values()):
                raise ValueError("incomplete input buffer fuses")
            chip["ibuf"] = buffers
    bonds = {}
    for name, b in root.items():
        if name.startswith("bond "):
            entry = bonds[name.split()[1]] = {"pins": {k[4:]: v for k, v in b.items() if k.startswith("pin ")}}
            moved = {k.split()[1]: pad(v) for k, v in b.items() if k.startswith("io_special_override ")}
            if any(not k.startswith("GOE") for k in moved):
                raise ValueError("package-specific clock or reset pad")
            if moved:
                entry["goe"] = {k[3:]: v for k, v in moved.items()}
    # Speed grades have no names inside a device record; the dump names them in comments.
    speeds = {}
    for comment, name in re.findall(r"^// (.*)\nspeed (\S+) \{", text, re.M):
        for item in comment.split():
            device, _, grade = item.partition("--")
            speeds.setdefault(device, []).append(int(grade))
    devices = {}
    for name, d in root.items():
        if name.startswith("device "):
            code = name.split()[1]
            devices[code.upper()] = {
                "chip": d["chip"], "speeds": sorted(speeds[code]),
                "packages": {k[5:].upper(): v for k, v in d.items() if k.startswith("bond ")},
            }
    tiles = {k: root["bstile " + k] for k in ("MC_BITS", "BLOCK_BITS", "GLOBAL_BITS")}
    for tile in tiles.values():
        if any(f.get("inv", erased) != erased for f in tile.values()):
            raise ValueError("a setting is on in the erased device")
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "erased": erased,
            "chips": chips, "bonds": bonds, "devices": devices, "tiles": tiles}


def main():
    db = {"source": "https://github.com/prjunnamed/prjcombine databases/xc9500*.txt",
          "revision": sys.argv[2], "license": "0BSD", "families": {}}
    for family in FAMILIES:
        text = (Path(sys.argv[1]) / f"{family.lower()}.txt").read_bytes().decode().replace("\r\n", "\n")
        db["families"][family] = convert(text, int(family == "XC9500"))
    raw = json.dumps(db, sort_keys=True, separators=(",", ":")).encode()
    (LIB / "open_pld.json.gz").write_bytes(gzip.compress(raw, 9, mtime=0))
    with (LIB / "open_pld.tsv").open("w", newline="") as stream:
        out = csv.writer(stream, delimiter="\t", lineterminator="\n")
        out.writerow(["family", "device", "part", "package", "macrocells", "ios", "speeds"])
        for family in FAMILIES:
            data = db["families"][family]
            for device, d in data["devices"].items():
                for package, bond in sorted(d["packages"].items()):
                    ios = sum(v.startswith("IOB_") for v in data["bonds"][bond]["pins"].values())
                    out.writerow([family, device, f"{device}-{package}", package,
                                  18 * data["chips"][d["chip"]]["blocks"], ios, ",".join(map(str, d["speeds"]))])


if __name__ == "__main__":
    main()

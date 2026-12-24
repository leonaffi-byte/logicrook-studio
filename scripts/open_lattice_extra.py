#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Check additional MachXO2/3D orders and translate pin maps from public models."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

from open_lattice_machxo import identity, pads

ROOT = Path(__file__).resolve().parents[1]
# Downloads from https://www.latticesemi.com/api/document/download?id=...
HASHES = {
    39406: "a81234576b8c7e7f4817f730547a9f97fe623eae74b818ddc0a548fc4042579b",
    39407: "0096d72640debb14d6e36c00e366719afb7ea26e7f1bb335f535fe10805ec592",
    39409: "54b318e76cd1b0cca4820a859a7f647baf299c2947c44d1dfc6a2ec8607aee46",
    39410: "8f0646d08086831c65317b802a363c1d90ef0d412b34cc462a8fc116e778174f",
    52627: "5f0e343599c4b513d23638c1e6c6ea12e97484919997d15f1f153ba6fa2eef4c",
    52641: "6a15381e7d31e2b94f58b32d9b3c1a6e6e814fcaf316eac9741c4d490c985399",
    52640: "96fd90715a55a480f5b92b7825dfc0532ad0d847c2cb868e89bf9eff4486a2cf",
    54458: "731ab5f8571f44a8b3c9b1cb683e138427cd2225aea62e4b2b4b639feb9ace24",
}


def translated(src, trellis, die, doc, package, donor, target, reference=None):
    """Join package pins at the same physical PIO, checking BSDL and Trellis."""
    db = json.loads((trellis / "MachXO3D" / die / "iodb.json").read_text())
    table = (src / str(doc)).read_text(encoding="ascii")
    bonds = db["packages"][donor]
    result = []
    for row in csv.DictReader(table[table.index("PAD,Pin/Ball"):].splitlines()):
        site = row["Pin/Ball Function"]
        ball, via = row[package], row[donor]
        if site not in target or via not in bonds or ball == "-":
            continue
        if target[site][0] != ball:
            raise ValueError(f"BSDL disagrees with pinout for {site} in {package}")
        if reference and reference.get(site) != (via, *target[site][1:]):
            raise ValueError(f"Boundary cell mismatch for {site} via {donor}")
        loc = bonds[via]
        x, y, pio = loc["col"], loc["row"], loc["pio"]
        meta = next(m for m in db["pio_metadata"] if loc.items() <= m.items())
        bank = str(meta["bank"])
        if (site[2:] != f"{y if site[1] in 'LR' else x+1}{pio}"
                or bank != row.get("Bank", row.get("BANK"))):
            raise ValueError(f"Unexpected {die} pad at {site}, {via}")
        if re.search(r"JTAG|PROGRAM|INITN|DONE|TCK|TDI|TDO|TMS|CFG|SPI|SN|MCLK|SCL|SDA",
                     meta.get("function", "") + " " + row["Dual Function"]):
            continue
        result.append(f"{die}\t{package}\t{ball}\t{via}\t{site}\t{bank}\tX{x}/Y{y}/PIO{pio}")
    if not result:
        raise ValueError(f"Empty translation for {die} {package}")
    return result


def generate(src, trellis):
    for num, expected in HASHES.items():
        if sha256((src / str(num)).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected Lattice document revision {num}")
    db = json.loads((trellis / "devices.json").read_text())["families"]
    orders = ["device\tdie\tpackage\tpart\trouter\tidcode"]
    pins = ["die\tpackage\tpin\trouter_pin\tsite\tbank\tbel"]
    known = set(re.split(r"[\s,]+", (ROOT / "lib/lattice_parts.tsv").read_text()))

    def add(model, die, package, suffix, router, code):
        part = model + suffix
        if part in known or router not in known or part.split("-")[-1][0] != router.split("-")[-1][0]:
            raise ValueError(f"Invalid target or proxy for {part}")
        known.add(part)
        orders.append("\t".join((model, die, package, part, router, code)))

    # FPGA-DS-02056, automotive grade with voltage regulator.
    for size, start in [(256, 39406), (640, 39409)]:
        die = f"LCMXO2-{size}"
        for package, suffix, num in [("CSBGA132", "MG132", start), ("TQFP100", "TG100", start+1)]:
            code = identity((src / str(num)).read_text(encoding="ascii"))
            if db["MachXO2"]["devices"][die]["variants"][die+"HC"]["idcode"] != code:
                raise ValueError(f"Bad IDCODE for {die}")
            add(f"LAMXO2-{size}", die, package, f"HC-5{suffix}E", f"{die}HC-5{suffix}I", code)

    # FPGA-DS-02026. HC uses the same speed grade and variant on CABGA256.
    die = "LCMXO3D-4300"
    with ZipFile(src / "54458") as z:
        models = {pkg: z.read(next(n for n in z.namelist() if pkg in n)).decode("ascii")
                  for pkg in ("CABGA256", "FTBGA256", "QFN72")}
    for package, suffix in [("FTBGA256", "FTG256"), ("QFN72", "SG72")]:
        code = identity(models[package])
        if code != identity(models["CABGA256"]):
            raise ValueError("Inconsistent MachXO3D-4300 BSDL IDCODEs")
        pins.extend(translated(src, trellis, die, 52641, package, "CABGA256",
                               pads(models[package]), pads(models["CABGA256"])))
        for speed in "65":
            for temp in "CI":
                add(die, die, package, f"HC-{speed}{suffix}{temp}",
                    f"{die}HC-{speed}BG256{temp}", code)

    # Keep the ZC speed table by routing via the 400-ball part. The HE
    # variant has a distinct Verify ID, also used in its Trellis WLCSP69 entry.
    die = "LCMXO3D-9400"
    model = "LAMXO3D-9400"
    variants = db["MachXO3D"]["devices"][die]["variants"]
    bsm = (src / "52627").read_text(encoding="ascii")
    if variants[model+"ZC"]["idcode"] != identity(bsm):
        raise ValueError("Bad MachXO3D-9400 ZC IDCODE")
    pins.extend(translated(src, trellis, die, 52640, "CABGA484", "CABGA400", pads(bsm)))
    add(model, die, "CABGA484", "ZC-2BG484E", model+"ZC-2BG400E", identity(bsm))
    for count in [256, 484]:
        add(model, die, f"CABGA{count}", f"HE-5BG{count}E", f"{die}HC-5BG{count}I",
            variants[model+"HE"]["idcode"])
    return {"extra": orders, "extra_pins": pins}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("documents", type=Path)
    parser.add_argument("trellis", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for table, lines in generate(args.documents, args.trellis).items():
        path = ROOT / f"lib/open_lattice_{table}.tsv"
        data = "\n".join(lines) + "\n"
        if args.check:
            if path.read_text() != data:
                raise SystemExit(f"Stale {path}")
        else:
            path.write_bytes(data.encode())
        print(path.name, len(lines) - 1)

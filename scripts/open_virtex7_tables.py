#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Generate single-die Virtex-7 tables from Project Combine (0BSD)."""
import argparse
import hashlib
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex5_block_tables import dsp_tables, ram_table
from open_virtex6_tables import REV, bits, choices, extract_bels, output, section

SHA = "62f9f842460c72ff96c088eed692c4e373892c4cd452bce16528e8473887adb4"


def devices(text):
    chips, packages, rows = {}, {}, []
    for name in re.findall(r"^device (x[cq]7v(?:585|x(?:330|415|485|550|690|980))t) ", text, re.M):
        dev = section(text, "device " + name, 0)
        body = section(text, "chip " + re.search(r"chip (\w+);", dev)[1], 0)
        cols = re.findall(r"^\t\t(io|clblm|clbll|bram|dsp|cfg|clk|cmt|gt)\b", body, re.M)
        regs = int(re.search(r"regs (\d+);", body)[1])
        center = int(re.search(r"reg_cfg REG(\d+)", body)[1])
        clk = int(re.search(r"reg_clk REG(\d+)", body)[1])
        mid, height = center * 50, regs * 50
        cfg = cols.index("cfg")
        holes = [[cfg-6, cfg, mid-50, mid+50]]
        pcie = [[int(v) for v in match] for match in
                re.findall(r"pcie[23] (?:[EW] )?X(\d+):X(\d+) Y(\d+):Y(\d+)", body)]
        holes.extend(pcie)
        ident = choices(section(text, "device_data " + name, 0))["IDCODE:D0"]
        model = name.upper()
        banks, sites = {}, {}
        for info, column in re.findall(r"\bio \{([^}]+)\}, // X(\d+)", body):
            x = int(column)
            for y, kind in re.findall(r"bank Y(\d+) (h[pr])io;", info):
                y = int(y)
                bank = (15 if x < cfg else 35) + y//50 - center
                banks[x, y//50] = kind
                for n in range(50):
                    sites[bank, n] = [x, y+n, int(n != 0 and n % 2 == 0)]
        chips[model] = dict(cols=cols, regs=regs, center=center, mid=mid, height=height,
                            holes=holes, id=ident, clk=clk, banks={f"{x},{r}": k for (x, r), k in banks.items()})

        def count(kind):
            return sum(height - sum(t-b for l, r, b, t in holes if l <= x < r)
                       for x, col in enumerate(cols) if col.startswith(kind))

        luts, brams = count("clb") * 8, count("bram") // 5
        if model == "XC7VX550T":
            # DS180, Virtex-7 device features. The full configuration grid is shared with VX690T.
            luts, brams = 86600 * 4, 1180
        for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", dev):
            part = model + "-" + pkg.upper()
            pads = {pin: sites[int(bank), int(i)] for pin, bank, i in
                    re.findall(r"pin (\w+) = IOB_(\d+)_(\d+);", section(text, "bond " + bond, 0))}
            assert pads and len(set(map(tuple, pads.values()))) == len(pads)
            speeds = re.findall(rf"combo {pkg} -(\w+);", dev)
            assert speeds
            if "485T" in model:
                continue
            packages[part] = pads
            rows.append(["Virtex-7", model, part, pkg.upper(), luts, len(pads), 32, brams, ",".join(speeds)])
    return chips, packages, rows


def clocks(text):
    """Two south BUFGs with fabric inputs, vertical repeaters and BUFHCEs."""
    bufg, rebuf, row, leaf = [section(text, "tile_class " + k, 2)
                             for k in ("CLK_BUFG_S", "CLK_BUFG_REBUF", "CLK_HROW", "HCLK")]

    def loc(tile, field):
        return [[int(i) if i else -1, int(m)*(32 if not i or tile is leaf else 64)+int(b)]
                for i, m, b in re.findall(r"(?:MAIN\[(\d+)\]|HCLK)\[(\d+)\]\[(\d+)\]", field)]

    def bit(tile, prefix):
        line, = [line for line in tile.splitlines() if line.strip().startswith(prefix + " ")]
        pos, = loc(tile, line)
        return pos

    def select(tile, mux, source):
        field, group = tile.split("mux " + mux + " @", 1)[1].split("}", 1)[0].split(" {")
        code = choices(group)[source]
        return [p for j, p in enumerate(reversed(loc(tile, field))) if code >> j & 1]

    result = []
    for g in range(2):
        bel = section(bufg, f"bel BUFGCTRL[{g}]", 3)
        inputs = [bit(bel, "input " + name) for name in ("S0", "CE0", "IGNORE1")]
        inputs.extend(bit(bel, "attribute " + name) for name in ("ENABLE", "CREATE_EDGE"))
        inputs.append(bit(bufg, f"progbuf CELL[0].GCLK[{g}]"))
        pin = f"IMUX_IMUX[{24+g}]"
        inputs += select(bufg, f"CELL[0].IMUX_BUFG_O[{2*g}]", "CELL[0]." + pin)
        repeat, rows, leaves = {}, {}, {}
        for side, other in (("S", "N"), ("N", "S")):
            repeat[side] = bit(rebuf, f"progbuf {side}.GCLK[{g}] = {other}.GCLK[{g}]")
            repeat["enable"+side] = bit(rebuf, f"wire_support {side}.GCLK[{g}]")
            leaves[side] = [bit(leaf, f"progbuf N.HCLK_BUF[{g}]")]
            leaves[side] += select(leaf, f"{side}.LCLK[{g}]", f"N.HCLK_BUF[{g}]")
        for side in "WE":
            bel = section(row, f"bel BUFHCE_{side}[{g}]", 3)
            rows[side] = [bit(row, f"progbuf CELL[1].GCLK_HROW[{g}]"),
                          bit(bel, "input CE"), bit(bel, "attribute ENABLE")]
            rows[side] += select(row, f"CELL[1].IMUX_BUFHCE_{side}[{g}]", f"CELL[1].GCLK_HROW[{g}]")
        result.append(dict(pin=pin, inputs=inputs, repeat=repeat, rows=rows, leaves=leaves))
    return result


def extract(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError(f"expected databases/virtex7.txt at {REV}")
    text = raw.decode()
    chips, packages, rows = devices(text)
    db = dict(chips=chips, packages=packages, rows=rows, mux={}, links={}, bel={}, drive={})
    inter = section(text, "tile_class INT", 2)
    for name, field, body in re.findall(r"mux (\S+) @(.*) \{\n([^}]+)\}", inter):
        db["mux"][name] = [bits(field), choices(body)]
    db["buffers"] = dict(re.findall(r"permabuf (\S+) = (\S+);", inter))
    for kind in ("PASS_W", "PASS_E", "PASS_S", "PASS_N"):
        db["links"][kind] = dict(re.findall(r"pass (\S+) = (\S+);", section(text, "connector_class " + kind, 2)))
    # Use only links present both within and across clock regions.
    for side in "NS":
        brk = section(text, "connector_class BRKH_" + side, 2)
        links = db["links"]["PASS_" + side]
        db["links"]["PASS_" + side] = {w: v for w, v in links.items() if f"pass {w} = {v};" in brk}
    extract_bels(db, text, ("CLBLL", "CLBLM"), 64)
    for bank in ("HP", "HR"):
        table = section(text, "table IOB_DATA" + ("_HR" if bank == "HR" else ""), 1)
        standards = ("LVCMOS18",) if bank == "HP" else ("LVCMOS18", "LVCMOS25", "LVCMOS33")
        db["drive"][bank.lower()] = {std: choices(section(table, f"row {std}_12", 2)) for std in standards}
        for shape in ("S", "N", "PAIR"):
            kind = f"IO_{bank}_{shape}"
            tile = section(text, "tile_class " + kind, 2)
            tmp = {"bel": {}}
            extract_bels(tmp, "tile_class IO {\n" + tile + "\n\t\t}", ("IO",), 64)
            for bel, data in tmp["bel"].items():
                if bel.startswith(("io.IOB", "io.OLOGIC", "io.ILOGIC")):
                    db["bel"][kind.lower() + bel[2:]] = data
    # Project X-Ray LIOI and RIOI ILOGIC_Y1/Y0.ZINV_D, also observed on VC709.
    for n, bit in enumerate((28*64+18, 29*64+45)):
        for bank in ("hp", "hr"):
            db["bel"][f"io_{bank}_pair.ILOGIC[{n}]"][1]["ZINV_D"] = [[bit], {}]
    bias = section(text, "table DRIVERBIAS", 1)
    field = re.search(r"attribute HR_DRIVERBIAS @([^;]+);", section(text, "tile_class HCLK_IO_HR", 2))[1]
    db["bias"] = [bits(field, 32), choices(section(bias, "row _1V8", 2))["DRIVERBIAS"]]
    db["clocks"] = clocks(text)
    db["ram"] = ram_table(text, 7)
    db["dsp"] = dsp_tables(text, 7)
    for p in "AB":
        for half in "LU":
            for j in range(15):
                assert db["ram"]["attrs"][f"MUX.ADDR{p}{half}{j}"][1]["INT"] == 0
    for table in [db["ram"], *db["dsp"]]:
        for name, (_, w) in table["pins"].items():
            assert w.startswith("OUT") or db["buffers"].get(w, w) in db["mux"] or "TIE."+name in table["attrs"], name
    return db


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = ap.parse_args()
    output(extract(args.database), 7, args.out)

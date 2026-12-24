"""Check the embedded native CLI scripts against the reference JEDEC sweeps."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_atf15
import open_pal


def check(cli, folder, row, tables):
    code = row["part"]
    with tempfile.TemporaryDirectory(prefix="jedec ") as d:
        work = Path(d)
        source = folder / "top.v"
        if folder.name in ("open-pld", "open-xpla"):
            if folder.name == "open-pld":
                from test_open_pld import MIXED, pinout
            else:
                from test_open_xpla import MIXED, pinout
            source = work / "mixed.v"
            source.write_text(MIXED)
            pins = work / "sample.pcf"
            pins.write_text("".join(f"set_io {key} {value}\n" for key, value in pinout(MIXED, code).items()))
        elif folder.name == "open-pal":
            stem = row["layout"][3:].lower()
            source = folder / (stem[2:] + ".v")
            layout = open_pal.Layout(code)
            logical = open_pal.gal.read_pins((folder / (stem + ".pcf")).read_text())
            pins = work / "sample.pcf"
            pins.write_text("".join(f"set_io {key} {layout.physical[p-1]}\n" for key, p in logical.items()))
        elif folder.name == "open-lc4k":
            from test_open_lc4k import constraints
            pins = work / "sample.pcf"
            pins.write_text(constraints(tables[row["layout"]]), encoding="ascii")
        elif folder.name == "open-gal":
            from test_open_gal import sweep_pcf
            pins = sweep_pcf(code, row["layout"], row["package"])
        elif folder.name == "open-spld":
            from test_open_spld import example_for, pins_for
            source, pins = example_for(row)
            pins = pins_for(pins, row["package"], work)
        elif folder.name == "open-xc2c":
            from test_open_xc2c import MIXED, pinout
            source, pins = work / "mixed.v", work / "sample.pcf"
            source.write_text(MIXED)
            pins.write_text("".join(f"set_io {key} {value}\n" for key, value in pinout(MIXED, code).items()))
        else:
            layout = open_atf15.Layout(code)
            pads = {k: v for v, k in layout.pads.items()}
            outs = sorted(set(layout.outputs) - layout.clocks)
            mapping = dict(a=pads["C2"], b=pads["E1"], e=pads["R"], clk=pads["C1"],
                           y=outs[0], q=outs[1], z=outs[-1])
            pins = work / "sample.pcf"
            pins.write_text("".join(f"set_io {k} {v}\n" for k, v in mapping.items()))
        out = work / "out"
        proc = subprocess.run([cli, "build", "--native", "--device", code, "--top", "top",
                               "--constraints", pins, source, "-o", out],
                              env=dict(os.environ, TMP=d, TEMP=d, TMPDIR=d),
                              capture_output=True, timeout=120)
        assert proc.returncode == 3, (code, proc.stdout[-400:], proc.stderr[-400:])
        report = json.loads((out / "bitstream.json").read_bytes())
        digest = hashlib.sha256((out / "design.jed").read_bytes()).hexdigest()
        assert report["part"] == code and report["verdict"] == "Unverified", code
        assert digest == report["sha256"] == row["sha256"], code
    return code


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", required=True, type=Path)
    p.add_argument("--jobs", default=3, type=int)
    p.add_argument("--lc4k", type=Path, help="include all ispMACH orders using this kit")
    args = p.parse_args()
    families = ["open-pld", "open-xpla", "open-pal", "open-gal", "open-atf15", "open-spld", "open-xc2c"]
    tables = {}
    if args.lc4k:
        from setup_lc4k import check as check_kit
        check_kit(args.lc4k)
        os.environ["FPGAFLOW_LC4K"] = str(args.lc4k.resolve())
        tables = json.loads((args.lc4k / "pads.json").read_bytes())
        families.append("open-lc4k")
    with ThreadPoolExecutor(args.jobs) as pool:
        for family in families:
            folder = ROOT / "results" / family
            with (folder / "sweep.csv").open() as f:
                rows = [r for r in csv.DictReader(f) if r.get("design", "mixed") == "mixed"]
            catalog = folder.name.replace("-", "_") + ".tsv"
            with (ROOT / "lib" / catalog).open() as f:
                assert {r["part"] for r in rows} == {r["part"] for r in csv.DictReader(f, delimiter="\t")}
            futures = [pool.submit(check, args.cli.resolve(), folder, row, tables) for row in rows]
            assert rows and len({f.result() for f in futures}) == len(rows)
            print(family, len(rows), "CLI images matched", flush=True)

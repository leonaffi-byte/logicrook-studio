#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Fast mutation checks, opt-in exact-order sweep and independent IceStorm replay."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_ice65 as ice

FOLDER = ROOT / "results/open-ice65"
DB = ice.database()
PART = "ICE65L04F-LCB132C"
FEATURES = ("counter", "ram", "ff", "pads", "tri", "fabric")
PINS = ("clk", "en", "rst", "led")


def catalog():
    with (ROOT / "lib/open_ice65.tsv").open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def assignments(impl):
    def distance(ball):
        x, y = impl.pads[ball][:2]
        return abs(x-impl.geom.x//2) + abs(y-impl.geom.y+1)
    balls = sorted((k for k, v in impl.pads.items() if v[0]), key=distance)
    clk = next(b for b in balls if impl.pads[b][:3] in impl.chip["gb"].values())
    balls.remove(clk)
    return dict(zip(PINS, [clk, *balls]))


def pcf(pins):
    return "".join(f"set_io {n} {ball}\n" for n, ball in pins.items())


def build(yosys, part, kind, w, text, fail=False):
    (w / "pins.pcf").write_text(text)
    cmd = [sys.executable, "-B", ROOT / "scripts/open_ice65.py", "--device", part,
           "--top", "top", "--source", FOLDER / (kind+".v"), "--pcf", w / "pins.pcf",
           "--yosys", yosys, "--out", w / "out"]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    result = w / "out/design.bin"
    if fail:
        assert proc.returncode == 1 and not result.exists() and b"failed" in proc.stderr
        return
    if proc.returncode:
        raise RuntimeError(f"{part} {kind} {proc.stderr!r}")
    info = json.loads((w / "out/summary.json").read_text())
    assert info["part"] == part and info["status"] == "experimental-unverified"
    assert info["sha256"] == hashlib.sha256(result.read_bytes()).hexdigest()
    assert info["bytes"] == result.stat().st_size and info["switches"] > 0
    return info


def sweep(yosys, write):
    rows, seen = [], set()
    for entry in catalog():
        part = entry["part"]
        pair = ice.target(part)
        pins = assignments(ice.Implementation(DB, *pair))
        for kind in (("counter",) if pair in seen else FEATURES):
            with tempfile.TemporaryDirectory() as tmp:
                info = build(yosys, part, kind, Path(tmp), pcf(pins))
                assert info["pins"] == pins
                rows.append([part, *pair, kind, *pins.values(), info["logic_cells"], info["ram_blocks"],
                             info["globals"], info["switches"], info["bytes"], info["sha256"]])
        seen.add(pair)
    print(len(rows), "images verified across", len(seen), "pairs")
    path = FOLDER / "sweep.csv"
    if write:
        with path.open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow("part device package case clk en rst led lc ram globals switches bytes sha256".split())
            writer.writerows(rows)
    else:
        with path.open() as f:
            assert list(csv.reader(f))[1:] == [list(map(str, row)) for row in rows]


def synth(yosys, kind, folder):
    return ice.synthesize(yosys, "top", [FOLDER / (kind+".v")], folder, folder / "synth.log")


def independent(yosys, folder, spread=False):
    """Generate with the same graph on LP1K. Run from Linux with IceStorm in PATH."""
    for kind in FEATURES:
        w = folder / kind
        w.mkdir(parents=True)
        impl = ice.Implementation(DB, "ICE40LP1K", "CM49")
        pins = dict(zip(PINS, ("G3", "B1", "C5", "A4"))) if spread else assignments(impl)
        (w / "pins.pcf").write_text(pcf(pins))
        impl.place(synth(yosys, kind, w), pins)
        image, _ = impl.encode()
        impl.check(image)
        (w / "design.bin").write_bytes(image)
        print("LP1K", kind, hashlib.sha256(image).hexdigest())
    if not spread:
        independent(yosys, folder / "spread", True)


def replay(folder, cells):
    with (FOLDER / "lp1k.csv").open() as stream:
        records = list(csv.DictReader(stream))
    for row in records:
        kind = row["case"]
        w = folder / row["layout"] / kind
        assert hashlib.sha256((w / "design.bin").read_bytes()).hexdigest() == row["sha256"]

        def run(*args, **kwargs):
            subprocess.run(args, cwd=w, check=True, timeout=60, **kwargs)

        run("iceunpack", "design.bin", "design.asc")
        run("icepack", "design.asc", "repacked.bin")
        repacked = (w / "repacked.bin").read_bytes()
        assert repacked.removeprefix(bytes.fromhex("ff0000ff")) == (w / "design.bin").read_bytes()
        with (w / "chip.v").open("w") as f:
            run("icebox_vlog", "-R", "-s", "-p", "pins.pcf", "-d", "cm49", "design.asc", stdout=f)
        tb = "compare.v" if kind == "counter" else "compare_io.v"
        run("iverilog", "-g2012", "-DNO_ICE40_DEFAULT_ASSIGNMENTS", "-D"+kind.upper(),
            "-s", "tb", "-o", "simulation", "chip.v", FOLDER / (kind+".v"), FOLDER / tb, cells)
        run("vvp", "simulation")


class Driver(unittest.TestCase):
    def test_catalog(self):
        entries = catalog()
        self.assertEqual(50, len({e["part"] for e in entries}))
        self.assertEqual(14, len({ice.target(e["part"]) for e in entries}))
        for e in entries:
            impl = ice.Implementation(DB, *ice.target(e["part"]))
            pins = assignments(impl)
            self.assertEqual(pins, ice.constraints(pcf(pins), impl.pads))

    def test_sweep_records(self):
        with (FOLDER / "sweep.csv").open() as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual(len(records), 120)
        self.assertEqual([r["part"] for r in records if r["case"] == "counter"],
                         [r["part"] for r in catalog()])
        self.assertEqual({(r["device"], r["package"], r["case"]) for r in records},
                         {(*ice.target(e["part"]), kind) for e in catalog() for kind in FEATURES})
        for r in records:
            self.assertRegex(r["sha256"], "^[a-f0-9]{64}$")
            self.assertEqual(int(r["ram"]), int(r["case"] == "ram"))
            self.assertGreater(int(r["switches"]), 0)

    def test_guards(self):
        impl = ice.Implementation(DB, *ice.target(PART))
        for text in ("set_io a A99", "set_io a A7\nset_io a A6", "set_io a A7\nset_io b A7", "exec foo"):
            with self.assertRaises(ValueError):
                ice.constraints(text, impl.pads)
        for code in ("ICE65L04", "ICE65P04F-LCB196C", "ICE65L08F-TCB284X"):
            with self.assertRaises(ValueError):
                ice.target(code)

    def test_image_mutations(self):
        impl = ice.Implementation(DB, *ice.target(PART))
        design = dict(ports={"a": dict(direction="input", bits=[2]),
                             "b": dict(direction="output", bits=[3])},
                      cells={"lut": dict(type="SB_LUT4", connections={"I0": [2], "O": [3]},
                                         parameters={"LUT_INIT": "0101010101010101"})})
        impl.place(design, {"a": "A6", "b": "D8"})
        image, _ = impl.encode()
        self.assertGreater(impl.check(image), 0)
        for index in (0, 9, 16, 30, len(image)-4, len(image)-1):
            bad = bytearray(image)
            bad[index] ^= 1
            with self.assertRaises(ValueError):
                impl.check(bytes(bad))
        for kind in ("lut", "pad", "route", "clock", "ram"):
            tiles, clocks, ram = impl.geom.unpack(image)
            if kind == "clock":
                clocks.add((0, 15, 1))
            elif kind == "ram":
                ram.add((0, 1, 1))
            elif kind == "route":
                loc, wire = next(((x, y), name) for x, y, name in impl.sinks)
                field = DB["tiles"][impl.kinds[loc]]["mux"][wire][0]
                tiles[loc].difference_update(field)
            else:
                key = "LUT_INIT" if kind == "lut" else "PIN_TYPE"
                loc, field = next(k for k, v in impl.fields.items() if key in v[1])
                tiles[loc].symmetric_difference_update([field[0]])
            mutated = impl.geom.pack(tiles, clocks, ram)
            self.assertNotEqual(mutated, image)
            with self.assertRaises(ValueError):
                impl.check(mutated)
        # Detect a disagreement with synthesis even when low-level fields agree.
        design["cells"]["lut"]["parameters"]["LUT_INIT"] = "0"
        with self.assertRaisesRegex(ValueError, "Decoded LUT"):
            impl.check(image)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--yosys", type=Path)
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--write-evidence", action="store_true")
    parser.add_argument("--lp1k", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--cells", type=Path)
    args = parser.parse_args()
    if args.yosys:
        tool = args.yosys.resolve()
        if args.lp1k:
            independent(tool, args.lp1k)
        for part, text in [(PART, "set_io clk A7"), ("ICE65P04F-LCB196C", "")]:
            with tempfile.TemporaryDirectory() as tmp:
                build(tool, part, "counter", Path(tmp), text, True)
        if args.sweep:
            sweep(tool, args.write_evidence)
    if args.replay:
        replay(args.replay, args.cells.resolve())
    unittest.main(argv=[__file__])


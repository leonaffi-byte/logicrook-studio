"""Test all eight PAL maps. --sweep runs each order through Yosys and MAME jedutil."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
EX = ROOT / "results/open-pal"
sys.path.insert(0, str(ROOT / "scripts"))
import open_pal as pal
import open_pal_catalog

_JEDUTIL_LOCK = threading.Lock()


def _run_jedutil(jedutil_cmd, image, name):
    if str(jedutil_cmd).startswith("wsl:"):
        _, distro, bin_path = str(jedutil_cmd).split(":", 2)
        s = str(Path(image).resolve())
        wsl_path = "/mnt/" + s[0].lower() + s[2:].replace("\\", "/")
        with _JEDUTIL_LOCK:
            return subprocess.check_output(["wsl", "-d", distro, "--", bin_path, "-view", wsl_path, name], text=True)
    return subprocess.check_output([jedutil_cmd, "-view", image, name], text=True)


def equations(kind):
    # Independent expected logical DIP pins and next-state equations for the examples.
    high = 19 if kind.startswith("PAL16") else 22
    if kind.endswith("L8"):
        a, b, en = (2, 3, 4) if high == 19 else (1, 23, 13)
        return (f"/o{high-1} = i{a} & i{b} o{high-1}.oe = vcc "
                f"/o{high} = /i{a} & /i{b} + i{a} & i{b} o{high}.oe = i{en}")
    n = int(kind[-1])
    first = high - 3 - n // 2
    last = first + n - 1
    expected = f"/rf{first} := /i2 & /rf{last} + i2 & rf{last} rf{first}.oe = OE"
    for i in range(first + 1, last + 1):
        expected += f" /rf{i} := /rf{i-1} rf{i}.oe = OE"
    return expected


def sweep(opts):
    def check(code):
        layout = pal.Layout(code)
        stem = layout.name[3:].lower()
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            pcf = work / "pins.pcf"
            template = pal.gal.read_pins((EX / (stem + ".pcf")).read_text())
            pcf.write_text("".join(f"set_io {key} {layout.physical[p-1]}\n" for key, p in template.items()))
            result = pal.build(SimpleNamespace(device=code, pcf=pcf, top="top", yosys=opts.yosys,
                               out=work / "out", source=[EX / (stem[2:] + ".v")]))
            image = work / "out/design.jed"
            decoded = _run_jedutil(opts.jedutil, image, layout.name)
            actual = " ".join(decoded.split("Equations:")[-1].split())
            if actual != equations(layout.name):
                raise RuntimeError(f"{code} MAME equations differ: {actual}")
            if template != result["logical_pins"]:
                raise RuntimeError(f"{code} pin mismatch")
            return [code, layout.name, layout.package, result["fuses"], result["combinations"], result["sha256"]]
    with ThreadPoolExecutor(max_workers=opts.jobs) as pool:
        rows = list(pool.map(check, pal.parts()))
    with opts.sweep.open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([
            ["part", "layout", "package", "fuses", "combinations", "sha256"], *rows])
    print(f"Matched MAME jedutil equations for {len(rows)} builds")


class TestPal(unittest.TestCase):
    def test_table(self):
        catalog = open_pal_catalog.catalog()
        self.assertEqual(catalog, [tuple(v.values()) for v in pal.parts().values()])
        self.assertEqual(len({r[3] for r in catalog}), 8)
        with self.assertRaises(ValueError):
            pal.Layout("PAL16R4")

    def test_input_pairs(self):
        for n, right in [(16, [1, 18, 17, 16, 15, 14, 13, 11]),
                         (20, [1, 23, 21, 20, 19, 18, 17, 16, 14, 13])]:
            for kind in ("L8", "R4", "R6", "R8"):
                layout = pal.Layout(f"PAL{n}{kind}-5PC")
                self.assertEqual(layout.columns[::2], list(range(2, 2 + n//2)))
                self.assertEqual(layout.columns[1::2], right if kind == "L8" else
                                 list(range(n+3, 3+n//2, -1)))

    def test_pins(self):
        for part, (clk, oe, top, nc) in {
            "PAL16R8-4JC": (24, 7, 22, 1), "PAL16R8-5PC": (1, 11, 19, 10),
            "PAL20R8-5JC": (2, 16, 26, 1), "PAL20R8ACNL": (1, 16, 26, 5),
        }.items():
            layout = pal.Layout(part)
            self.assertEqual(layout.normalize({"clk": clk, "oe": oe, "q": top}),
                             {"clk": 1, "oe": layout.oe, "q": layout.outputs[0]})
            with self.assertRaises(ValueError):
                layout.normalize({"a": nc})

    def test_polarity_and_corruption(self):
        for model in ("PAL16L8-5PC", "PAL20L8-5PC"):
            layout = pal.Layout(model)
            y = layout.outputs[0]
            data = ({y: 6}, set(), {2: 10, 3: 12}, 15, {y: 10})
            bits = pal.fit(layout, *data)
            self.assertEqual(bits[:4], [0, 1, 1, 1])
            self.assertEqual(bits[layout.width:layout.width + 6], [1, 0, 1, 1, 1, 0])
            for address in (0, layout.width + 1):
                corrupt = bits.copy()
                corrupt[address] ^= 1
                with self.assertRaises(ValueError):
                    pal.verify(layout, corrupt, *data)

    def test_fixed_registers(self):
        layout = pal.Layout("PAL16R4-5PC")
        regs = layout.registered
        args = ({p: 0 for p in regs}, regs, {11: 2}, 3)
        good = dict.fromkeys(regs, 1)
        pal.verify(layout, pal.fit(layout, *args, good), *args, good)
        for wrong in (dict.fromkeys(regs, 2), {}, {15: 1}):
            with self.assertRaises(ValueError):
                pal.fit(layout, *args, wrong)
        with self.assertRaises(ValueError):
            pal.fit(layout, {}, set(), {}, 1, {})

    def test_budget(self):
        layout = pal.Layout("PAL16L8-5PC")
        # Four-input parity needs eight products, leaving no room for the OE.
        with self.assertRaisesRegex(ValueError, "too many terms"):
            pal.fit(layout, {19: 0x6996}, set(), {2: 0xaaaa, 3: 0xcccc, 4: 0xf0f0, 5: 0xff00},
                    0xffff, {})

    def test_powerup_init_and_timing(self):
        # Bipolar registered PALs power up output HIGH (1): layout.powerup_pin_state == 1.
        self.assertEqual(pal.Layout("PAL16R8-5PC").powerup_pin_state, 1)
        # Sourced timing for AMD PAL16R8-5PC vs unsourced Cypress PALC16R8-15PC.
        import open_spld_timing
        mhz, timing = open_spld_timing.estimate_timing("PAL16R8-5PC", {19: {19, 2}}, {19}, {19})
        self.assertTrue(timing["available"])
        self.assertIsNotNone(mhz)
        self.assertEqual(timing["datasheet"]["fmax_mhz"], 125.0)
        # Cypress sold the same order code with a longer tCO than AMD.
        self.assertEqual(timing["clock_to_output_ns"], 5.0)
        mhz_l, timing_l = open_spld_timing.estimate_timing("PAL16L8-5PC", {19: {2, 3}}, set(), {19})
        self.assertTrue(timing_l["available"])
        self.assertIsNone(mhz_l)
        mhz_u, timing_u = open_spld_timing.estimate_timing("PALC16R8-15PC", {19: {19, 2}}, {19}, {19})
        self.assertFalse(timing_u["available"])
        self.assertIsNone(mhz_u)


if __name__ == "__main__":
    if "--sweep" in sys.argv:
        p = argparse.ArgumentParser()
        p.add_argument("--sweep", type=Path, required=True)
        p.add_argument("--yosys", default="yosys")
        p.add_argument("--jedutil", default="jedutil")
        p.add_argument("--jobs", type=int, default=3)
        sweep(p.parse_args())
    else:
        unittest.main()

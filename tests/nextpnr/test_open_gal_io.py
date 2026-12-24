"""Verify OE fuse rows against Galette and the original function."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_gal as gal


class Enables(unittest.TestCase):
    def test_cube(self):
        self.assertEqual(gal.enable_term(4, {2: 10, 3: 12}, 15), (-2, 3))
        self.assertIsNone(gal.enable_term(0, {}, 1))
        self.assertEqual(gal.enable_term(1, {}, 1), ())
        with self.assertRaises(ValueError):
            gal.enable_term(6, {2: 10, 3: 12}, 15)

    def test_corruption(self):
        for name in ("GAL16V8", "GAL20V8", "GAL16VP8", "GAL20VP8",
                     "GAL22V10", "PALCE22V10", "GAL18V10", "GAL26CV12", "GAL20RA10"):
            layout = gal.Layout(name)
            pin, row, _ = next(layout.blocks())
            bits = gal.encode(layout, {pin: (False, ((2,),))}, set(), "LOGIROOK", {pin: (-3,)})
            def check():
                gal.verify(layout, bits, {pin: 10}, set(), {2: 10, 3: 12}, 15, {pin: 3})
            check()
            bits[row * layout.width + layout.columns(False)[3] + 1] ^= 1
            with self.assertRaises(ValueError):
                check()


def sweep(args):
    cases = [
        ("ATF16V8B-15PU", "GAL16V8", True),
        ("GAL20V8B-10LP", "GAL20V8", True),
        ("GAL16VP8B-15LP", "GAL16VP8", False),
        ("GAL20VP8B-15LP", "GAL20VP8", False),
        ("ATF22V10C-10PU", "GAL22V10", True),
        ("PALCE22V10H-10PC", "PALCE22V10", False),
        ("GAL18V10B-10LP", "GAL18V10", False),
        ("GAL26CV12B-10LP", "GAL26CV12", False),
        ("GAL20RA10B-10LP", "GAL20RA10", True),
    ]
    for part, name, has_galette in cases:
        layout = gal.Layout(name)
        for reg in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                source = tmp / "top.v"
                source.write_text("module top(input a,b,e,clk,output y);reg q;"
                                  "always @(posedge clk) q<=a^b;"
                                  "assign y=(e & ~b) ? " + ("q" if reg else "(a^b)") + ":1'bz; endmodule")
                pcf = tmp / "pins.pcf"
                e_pin = 6 if layout.name == "GAL16VP8" else 5
                pcf.write_text(f"set_io a 3\nset_io b 4\nset_io e {e_pin}\n"
                               f"set_io clk {2 if layout.ra else 1}\nset_io y {layout.outputs[0]}\n")
                out = tmp / "build"
                build = SimpleNamespace(device=part, pcf=pcf, source=[source], out=out, top="top", yosys=args.yosys)
                if reg and layout.v8:
                    with unittest.TestCase().assertRaisesRegex(ValueError, "dedicated OE"):
                        gal.build(build)
                    assert not (out / "design.jed").exists()
                    continue
                result = gal.build(build)
                assert result["output_enables"] == {layout.outputs[0]: (-4, e_pin)}
                if args.galette and has_galette:
                    (out / "design.pld").rename(out / "reference.pld")
                    subprocess.run([args.galette, "reference.pld"], cwd=out, check=True, timeout=10)
                    actual, reference = [gal.decode((out / f"{f}.jed").read_bytes(), layout)
                                         for f in ("design", "reference")]
                    assert actual == reference, (part, reg, [i for i, (a,b) in enumerate(zip(actual,reference)) if a!=b][:20])
                print(part, "register" if reg else "combinational", "all fuses verified")


if __name__ == "__main__":
    if "--yosys" in sys.argv:
        p = argparse.ArgumentParser()
        p.add_argument("--yosys", required=True)
        p.add_argument("--galette")
        sweep(p.parse_args())
    else:
        unittest.main()

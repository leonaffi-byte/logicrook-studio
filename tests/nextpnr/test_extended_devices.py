"""Audit the optional FPGA databases and published routing evidence without hardware."""
import csv
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_series7
from benchmark_artix7 import matrix_parts
import kintex_layout
import series7_pins


def results(name):
    with (ROOT / "results" / name).open(newline="") as stream:
        return list(csv.DictReader(stream))


class ExtendedCoverage(unittest.TestCase):
    def test_all_order_codes_and_pin_counts(self):
        planned = {(model + pkg).lower() + "-" + grade: len(balls)
                   for model, pkg, grade, balls in check_series7.cases(extended=True)}
        records = results("series7/counter.csv")
        self.assertEqual(len(planned), 301)
        self.assertEqual(len(records), len(planned))
        self.assertEqual({r["part"]: int(r["usable_pins"]) for r in records}, planned)
        for row in records + results("series7/kintex_designs.csv") + results("series7/pins.csv"):
            self.assertEqual((row["formal"], row["simulation"]), ("pass", "pass"))
            self.assertEqual((row["readback"], row["reference_match"]), ("True", "True"))
            self.assertRegex(row["bit_without_timestamp_sha256"], r"^[0-9a-f]{64}$")

    def test_counter_profiles_match_every_enabled_order_code(self):
        standard = results("series7/profiles/counter.csv")
        artix = results("series7/profiles/artix7.csv")
        expected = {(d + p).lower() + "-" + g: len(balls)
                    for d, p, g, balls in check_series7.cases(extended=True)}
        self.assertEqual({r["part"]: int(r["usable_pins"]) for r in standard}, expected)
        self.assertEqual({r["part"] for r in artix}, set(matrix_parts(all_grades=True)))
        self.assertEqual((len(standard), len(artix)), (301, 140))
        previous = results("series7/profiles/previous_artix7.csv")
        self.assertEqual({r["part"]: r["image"] for r in previous},
                         {r["part"]: r["image"] for r in results("artix7/series7_router.csv")})
        before = {r["part"]: int(r["sites"]) for r in previous + results("series7/counter.csv")}
        savings = [before[r["part"]] - int(r["sites"]) for r in artix + standard]
        self.assertEqual((savings.count(1), savings.count(2)), (12, 429))
        for row in standard:
            self.assertEqual((row["assigned_pins"], row["reference_match"]), ("10", "True"))
        for row in artix:
            self.assertEqual((row["native_reference_match"], row["bitstream_match"]), ("True", "True"))
        for row in standard + artix:
            self.assertEqual((row["formal"], row["simulation"], row["readback"]), ("pass", "pass", "True"))
            self.assertEqual((row["lut"], row["sites"], row["ff"]), ("43", "22", "34"))
            for field in ("bit_without_timestamp_sha256", "fasm_sha256"):
                self.assertRegex(row[field], r"^[0-9a-f]{64}$")

    def test_gowin_reference_images_and_ubga225_clock(self):
        reference = results("gowin/reference.csv")
        expected = {(r["device"], r["part"]): r["reference_image_sha256"] for r in reference}
        self.assertEqual((len(reference), len(expected)), (298, 298))
        for table in ("counter", "area_counter"):
            rows = results(f"gowin/{table}.csv")
            self.assertEqual(len(rows), 298)
            self.assertEqual({(r["device"], r["part"]) for r in rows}, set(expected))
            if table == "counter":
                self.assertEqual({(r["device"], r["part"]): r["image_sha256"] for r in rows}, expected)
            pins = [r["clk"] for r in rows if r["device"] == "GW5AT-60B" and r["package"] == "UBGA225"]
            self.assertEqual(pins, ["K3"] * 3)

    def test_all_restored_pins_and_designs(self):
        expected = {(r["device"] + r["package"]).lower() + "-1": len(r["missing_pins"].split(","))
                    for r in check_series7.table("series7_packages.tsv") if r["missing_pins"] != "-"}
        actual = {r["part"]: int(r["restored_outputs"]) for r in results("series7/pins.csv")}
        self.assertEqual(expected, actual)
        self.assertEqual(sum(actual.values()), 648)
        designs = {(r["part"], r["design"]) for r in results("series7/kintex_designs.csv")}
        self.assertEqual(designs, {(part, top) for part in check_series7.KINTEX_PARTS
                                   for top in ("crc8", "acc8", "fir")})

    def test_unqualified_layout_inputs_are_rejected(self):
        for module in (kintex_layout, series7_pins):
            with self.assertRaises(ValueError):
                module.generate(None, None, b"unverified")
        with self.assertRaisesRegex(ValueError, "Unconfirmed pin"):
            kintex_layout.pins_for({"X": {"sites": {"IOB_X0Y0": "IOB33"},
                                          "pin_functions": {"IOB_X0Y0": "IO_25_13"}}},
                                    {"A1": ("12", "0")})

    def test_gw5a_product_paths(self):
        designs = {"dot", "dotsgn", "mac", "macsub", "mulsgn", "mulshared",
                   "mulinreg", "mulsquare", "mulcomb", "mulout"}
        for name_csv, grade, delays in [
            ("products", "C2/I1", {"3.337", "3.347"}),
            ("products_c1", "C1/I0", {"3.871", "3.883"}),
        ]:
            records = results(f"gowin/{name_csv}.csv")
            pairs = {(r["design"], r["objective"]): r for r in records}
            self.assertEqual(len(records), 2 * len(designs))
            self.assertEqual(set(pairs), {(name, mode) for name in designs
                                         for mode in ("performance", "minimum-area")})
            for (name, mode), row in pairs.items():
                with self.subTest(design=name, objective=mode):
                    self.assertEqual(row["part"], "GW5A-EV25PG256C" + grade)
                    self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
                    self.assertEqual(int(row["dsp"]), 4 if name in ("dot", "dotsgn") else 1)
                    self.assertRegex(row["image"], r"^[0-9a-f]{64}$")
                    self.assertRegex(row["cst"], r"^[0-9a-f]{64}$")
                    self.assertEqual(row["cst"], pairs[name, "performance"]["cst"])
                    if name == "mulout":
                        self.assertEqual((row["mhz"], row["path_delay_ns"]), ("", ""))
                    else:
                        self.assertIn(row["path_delay_ns"], delays)
                        self.assertGreater(float(row["mhz"]), float(row["target"]))

    def test_gowin_registered_multiplier_pairs(self):
        from check_gowin_outputs import cases

        rows = results("gowin/output_registers.csv")
        expected = {(target, mode, case): width for target, mode, case, _, _, width in cases()}
        self.assertEqual(len(rows), 32)
        for row in rows:
            device, part, case = row["device"], row["part"], row["design"]
            width = expected.pop((device + ":" + part, row["objective"], case))
            self.assertEqual(int(row["width"]), width)
            self.assertEqual(row["dsp"], "MULT9X9" if width <= 9 else "MULT18X18")
            self.assertEqual(row["reset"], "sync" if case in ("small8", "mul16") else "none")
            self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
            es = part.endswith("EES")
            fast = row["objective"] == "fast-build"
            saved = 0 if es or case == "mul16" else (16 if fast else 8)
            self.assertEqual(int(row["moved"]), saved)
            for key in ("image", "previous_image", "synth", "pins"):
                self.assertRegex(row[key], "^[0-9a-f]{64}$")
            for key in ("lut4", "dff"):
                self.assertEqual(int(row["previous_" + key]) - int(row[key]), saved)
            self.assertEqual(int(row["registers"]), int(row["dff"]) + saved
                             + (8 if case == "mul16" and not es else 0))
            for k in ("mhz", "previous_mhz"):
                if es:
                    self.assertEqual(row[k], "")
                else:
                    self.assertGreaterEqual(float(row[k]), 30)
            if saved:
                self.assertEqual((row["stock_match"], row["bypass_changed"]), ("yes", "yes"))
                self.assertNotEqual(row["image"], row["previous_image"])
            else:
                self.assertEqual(row["image"], row["previous_image"])
                self.assertEqual(row["mhz"], row["previous_mhz"])
        self.assertFalse(expected)

    def test_gw5a_output_registers(self):
        records = results("gowin/gw5a_registers.csv")
        pairs = {(r["design"], r["objective"], r["request"]): r for r in records}
        self.assertEqual(len(pairs), 12)
        self.assertEqual(len(records), len(pairs))
        for name, mode, saved in [
            ("fir", "minimum-area", 256), ("mulsgn", "minimum-area", 32),
            ("mulout", "minimum-area", 16), ("mulshared", "minimum-area", 0),
            ("mulsgn", "performance", 0), ("mulsgn", "fast-build", 0),
        ]:
            base, trial = (pairs[name, mode, key] for key in ("off", "untimed"))
            for row in (base, trial):
                self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
                self.assertEqual(row["part"], "GW5A-EV25PG256CC2/I1")
            for key in ("synth", "cst", "alu", "dsp"):
                self.assertEqual(base[key], trial[key])
            for key in ("lut4", "dff"):
                self.assertEqual(int(base[key]) - int(trial[key]), saved)
            self.assertEqual(base["timing"], "met")
            self.assertEqual(int(trial["moved"]), saved)
            if saved:
                self.assertEqual((trial["timing"], trial["mhz"]), ("not run", ""))
                self.assertEqual((trial["stock_match"], trial["bypass_changed"]), ("yes", "yes"))
            else:
                self.assertEqual((base["image"], base["mhz"]), (trial["image"], trial["mhz"]))

    def test_untimed_gowin_grades(self):
        lines = (ROOT / "lib/gowin_parts.tsv").read_text().splitlines()
        parts = list(csv.DictReader((s for s in lines if not s.startswith("#")), delimiter="\t"))
        self.assertEqual(len(parts), 460)
        expected = {("GW1NZ-1", f"GW1NZ-ZV1{pkg}{speed}")
                    for pkg in ("CS16", "FN32", "FN32F", "QN48") for speed in ("I2", "I3")}
        expected.add(("GW2A-18", "GW2A-LV18PG256EES"))
        untimed = {(r["device"], r["part"]): r for r in parts if r["build"] == "untimed"}
        self.assertEqual(set(untimed), expected)
        for name in ("untimed", "untimed_area"):
            records = results(f"gowin/{name}.csv")
            self.assertEqual(len(records), 9)
            self.assertEqual({(r["device"], r["part"]) for r in records}, expected)
            for row in records:
                entry = untimed[row["device"], row["part"]]
                self.assertTrue(all(row[k] == v for k, v in entry.items()))
                self.assertEqual(row["mhz"], "")
                self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
                self.assertRegex(row["image_sha256"], r"^[0-9a-f]{64}$")

    def test_untimed_serial_crc_pin_assignments(self):
        from check_gowin import cases

        jobs = {part["part"]: (part, pins) for part, _, pins in cases(untimed=True)}
        table = results("gowin/untimed_serial.csv")
        self.assertEqual(len(table), 18)
        self.assertEqual({(r["part"], r["objective"]) for r in table},
                         {(part, mode) for part in jobs for mode in ("performance", "minimum-area")})
        for row in table:
            part, pins = jobs[row["part"]]
            self.assertEqual((row["device"], row["package"]), (part["device"], part["package"]))
            pads = {row[key] for key in ("clk", "rst", "din", "dout")}
            self.assertEqual(len(pads), 4)
            self.assertTrue(pads <= pins.keys())
            self.assertIn("GCLK", pins[row["clk"]]["functions"])
            self.assertEqual(row["seeds"], "2")
            self.assertIn(row["selected_seed"], ("1", "2"))
            self.assertEqual((row["mhz"], row["lut4"], row["ff"]), ("", "32", "32"))
            self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
            self.assertRegex(row["image_sha256"], r"^[0-9a-f]{64}$")

    def test_gw1n2_separate_from_stock(self):
        lines = (ROOT / "lib/gowin_parts.tsv").read_text().splitlines()
        parts = list(csv.DictReader((s for s in lines if not s.startswith("#")), delimiter="\t"))
        enabled = {(r["device"], r["part"]) for r in parts if r["build"] == "yes"}
        stock = {(r["device"], r["part"]) for r in results("gowin/counter.csv")}
        legacy_results = results("gowin/legacy.csv")
        archived = {(r["device"], r["part"]) for r in legacy_results}
        self.assertEqual(len(enabled), 451)
        self.assertEqual(len(archived), 142)
        self.assertEqual(len(legacy_results), len(archived))
        self.assertFalse(stock & archived)
        for row in legacy_results:
            self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
            self.assertRegex(row["image_sha256"], r"^[0-9a-f]{64}$")
        for name in ("gw1n2", "gw1n2_area"):
            records = results(f"gowin/{name}.csv")
            extra = {(r["device"], r["part"]) for r in records}
            self.assertEqual(len(records), 11)
            self.assertEqual(extra, enabled - stock - archived)
            self.assertEqual(enabled, extra | stock | archived)
            for row in records:
                self.assertEqual((row["device"], row["die"]), ("GW1N-1P5C", "GW1N-2"))
                self.assertEqual((row["simulation"], row["formal"]), ("pass", "pass"))
                self.assertRegex(row["image_sha256"], r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: MPL-2.0
"""Static timing of the CPLD routes: the delay table, the path search and real builds.

  python test_open_cpld_timing.py [--yosys EXE] [--lc4k KIT] [--openfpga PREFIX]

Without --yosys only the table and the path search are tested. --lc4k adds an ispMACH 4000 build and
--openfpga, on Linux or WSL, a CoolRunner-II build. The whole run takes well under a minute.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests/nextpnr")]
import open_cpld_timing as ct
import open_pld as pld
import open_xpla as xpla
import test_open_pld
import test_open_xpla

TOOLS = argparse.Namespace(yosys=None, lc4k=None, openfpga=None)
FREQUENCIES = {"SYSTEM", "SYSTEM1", "SYSTEM2", "CNT", "MAX"}
# Published values that the sheet's own internal delays do not reach. The table keeps the slower number.
PESSIMISTIC = {("XA2C384", "11", "PSUD"), ("XA2C384", "11", "PSU1"), ("XA2C384", "11", "PSU2"),
               ("XC2C256", "7", "PD1"), ("XC2C384", "10", "PSUD"), ("XCR3064XL", "7", "SUF"),
               # The 4000Z sheet publishes tCO without the output routing delay of 0.4 ns.
               *(("LC4000ZC", s, "CO") for s in ("35", "37", "42", "5", "75"))}


def read(name):
    with (ROOT / "lib" / name).open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


class Table(unittest.TestCase):
    def test_external_parameters_follow_from_internal_ones(self):
        checked, slower = 0, set()
        for row in ct.table():
            for name, value in ct.derive(row["family"], row["internal"]).items():
                if name not in row["external"]:
                    continue
                checked += 1
                published = row["external"][name]
                # How much better than the sheet the derived value is, in ps or kHz.
                better = value * 1000 - published if name in FREQUENCIES else published - value
                limit = 1000 if name in FREQUENCIES else 100
                where = row["device"], row["speed"], name
                self.assertLessEqual(better, limit + 1e-6, where)
                if better < -limit:
                    slower.add(where)
        self.assertEqual(slower, PESSIMISTIC)
        self.assertGreater(checked, 900)

    def test_every_listed_grade(self):
        listed = set()
        for name in ("open_pld.tsv", "open_xpla.tsv"):
            listed |= {(r["device"], s) for r in read(name) for s in r["speeds"].split(",")}
        listed |= {(r["model"], s) for r in read("coolrunner2.tsv") for s in r["speeds"].split(",")}
        listed |= {(r["device"], re.search(r"-(\d+)", r["part"])[1]) for r in read("open_lc4k.tsv")}
        self.assertGreater(len(listed), 100)
        for device, speed in sorted(listed):
            _, info, note = ct.grade(device, speed)
            self.assertEqual((info["speed_grade"], info["assumed"], note), ("-" + speed, False, ""))

    def test_sources(self):
        for row in ct.table():
            self.assertRegex(row["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(row["url"].startswith("https://") and row["document"] and row["revision"])
            self.assertTrue(row["pages"] or row["document"] == "Project Combine", row["device"])
            self.assertTrue(all(v >= 0 for v in row["internal"].values()))

    def test_slowest_grade_is_assumed(self):
        for device, slowest in (("XC95108", "-20"), ("XC9536XL", "-10"), ("XCR3512XL", "-12"), ("XC2C384", "-10")):
            _, info, note = ct.grade(device)
            self.assertEqual((info["speed_grade"], info["assumed"]), (slowest, True))
            self.assertIn("slowest listed grade, " + slowest, note)

    def test_unknown_grade(self):
        for device, speed in (("XC9572XL", "4"), ("XC9999", None), ("LC4064V", "1")):
            with self.assertRaisesRegex(ValueError, "no sourced timing data"):
                ct.grade(device, speed)


def register(name, clock="clk", falling=False, kind="ff", **arcs):
    cell = ct.Cell(name, kind)
    cell.clock, cell.launch, cell.setup = {("pad", clock): (("GCK", 1000),)}, (("COI", 500),), 2000
    cell.falling, cell.recovery, cell.direct_out = falling, 700, (("AOI", 9000),)
    cell.through = (("LDI", 1500),) if kind == "latch" else ()
    for name, value in arcs.items():
        setattr(cell, name, value)
    return cell


def gate(name, data, **more):
    cell = ct.Cell(name)
    cell.data, cell.through = data, (("PDI", 100),)
    for name, value in more.items():
        setattr(cell, name, value)
    return cell


WAY = (("F", 1000), ("LOGI", 3000))      # 4 ns through the array
PIN = (("IN", 1500), ("LOGI", 3000))
OUT = (("OUT", 2000),)


class Search(unittest.TestCase):
    """Hand-made designs, with the expected numbers worked out by hand."""
    def report(self, widths={}, **cells):
        return ct.Analysis(cells, widths).report()

    def period(self, report, row=0):
        return report["register_to_register"][row]["period_ns"]

    def test_register_to_register(self):
        r = self.report(a=register("a"), b=register("b", data={("mc", "a"): WAY}))
        self.assertEqual(self.period(r), 0.5 + 4 + 2)
        self.assertEqual(r["register_to_register"][0]["mhz"], 153.84)  # rounded down
        self.assertEqual(r["register_to_register"][0]["path"], "clk -> a -> b")
        self.assertEqual(sum(float(x.split()[1]) for s in r["critical_path"] for x in s["delays"].split(" + ") if x),
                         r["critical_path"][-1]["ns"])

    def test_two_passes(self):
        r = self.report(a=register("a"), n=gate("n", {("mc", "a"): WAY}), b=register("b", data={("mc", "n"): WAY}))
        self.assertEqual(self.period(r), 0.5 + 4 + 0.1 + 4 + 2)
        self.assertEqual(r["register_to_register"][0]["array_passes"], 2)

    def test_setup_clock_to_output_and_pin_to_pin(self):
        r = self.report(a=register("a", data={("pad", "d"): PIN}, pad="q", out=OUT),
                        n=gate("n", {("pad", "d"): PIN}, pad="y", out=OUT))
        self.assertEqual(r["input_setup"], dict(ns=4.5 + 2 - 1, clock="clk", path="d -> a"))
        self.assertEqual(r["clock_to_output"]["ns"], 1 + 0.5 + 2)
        self.assertEqual((r["pin_to_pin"]["ns"], r["pin_to_pin"]["path"]), (4.5 + 0.1 + 2, "d -> n -> y"))
        self.assertNotIn("register_to_register", r)

    def test_opposite_edges_get_half_a_period(self):
        r = self.report(a=register("a"), b=register("b", falling=True, data={("mc", "a"): WAY}))
        self.assertEqual(self.period(r), 13)
        self.assertIn("opposite", r["register_to_register"][0]["edges"])

    def test_clock_enable_counts(self):
        r = self.report(a=register("a"), b=register("b", enable={("mc", "a"): WAY}, enable_setup=6000))
        self.assertEqual(self.period(r), 0.5 + 4 + 6)

    def test_minimum_pulse_width(self):
        r = self.report({"WLH": 5000}, a=register("a"), b=register("b", data={("mc", "a"): WAY}))
        self.assertEqual((self.period(r), r["register_to_register"][0]["limit"]), (10, "minimum clock pulse width"))

    def test_clock_crossing_is_named_and_not_timed(self):
        r = self.report(a=register("a", clock="ck1"), b=register("b", clock="ck2", data={("mc", "a"): WAY}))
        self.assertNotIn("register_to_register", r)
        self.assertEqual(r["not_analysed_clock_crossings"], ["ck1 -> ck2"])

    def test_each_clock_has_a_row(self):
        cells = {}
        for c, way in (("1", WAY), ("2", WAY + (("PTA", 1000),))):
            cells["a" + c] = register("a" + c, clock="ck" + c)
            cells["b" + c] = register("b" + c, clock="ck" + c, data={("mc", "a" + c): way})
        r = self.report(**cells)
        self.assertEqual([(x["clock"], x["period_ns"]) for x in r["register_to_register"]], [("ck2", 7.5), ("ck1", 6.5)])

    def test_combinational_loop_ends(self):
        r = self.report(x=gate("x", {("mc", "y"): WAY, ("pad", "d"): PIN}, pad="o", out=OUT), y=gate("y", {("mc", "x"): WAY}))
        self.assertTrue(r["loops_cut_at"])

    def test_open_latch_is_transparent(self):
        r = self.report(a=register("a"), l=register("l", kind="latch", data={("mc", "a"): WAY}),
                        b=register("b", data={("mc", "l"): WAY}))
        self.assertGreaterEqual(self.period(r), 0.5 + 4 + 1.5 + 4 + 2)

    def test_asynchronous_reset(self):
        r = self.report(a=register("a", direct={("pad", "rst"): PIN}, pad="q", out=OUT))
        self.assertEqual((r["pin_to_pin"]["ns"], r["pin_to_pin"]["path"]), (4.5 + 9 + 2, "rst -> a -> q"))
        r = self.report(a=register("a", direct={("pad", "rst"): PIN}, recovery=None))
        self.assertIn("set or reset recovery", r["not_covered"])
        r = self.report(a=register("a"), b=register("b", direct={("mc", "a"): WAY}))
        self.assertEqual(self.period(r), 0.5 + 4 + 0.7)

    def test_target(self):
        cells = dict(a=register("a"), b=register("b", data={("mc", "a"): WAY}))
        info = dict(widths={}, speed_grade="-7", assumed=False, source={})
        speed, timing = ct.analyse(cells, info, target=153.8)
        self.assertEqual((speed, timing["target_mhz"]), (153.84, 153.8))
        with self.assertRaisesRegex(ValueError, "timing target missed: clk reaches 153.84 MHz of 154 MHz"):
            ct.analyse(cells, info, target=154)
        with self.assertRaisesRegex(ValueError, "needs a path between registers"):
            ct.analyse(dict(a=register("a")), info, target=1)
        for bad in ("0", "-5", "nan", "inf", "x"):
            with self.assertRaises(ValueError):
                ct.target_mhz(bad)

    def test_made_up_names_stay_out(self):
        module = dict(ports={"d": dict(bits=[2, 3])}, netnames={
            "$auto$D:/src/file.v:3$1": dict(bits=[4], hide_name=1), "a.b$c": dict(bits=[5]), "s": dict(bits=[6]),
            "longer": dict(bits=[6]), "up": dict(bits=[7, 8], offset=2, upto=1)})
        self.assertEqual(ct.net_names(module), {2: "d[0]", 3: "d[1]", 6: "s", 7: "up[3]", 8: "up[2]"})


# One path of every kind, each once through the array.
PLAIN = """module top(input clk,a,b,output y,output reg q); reg r=0; initial q=0;
always @(posedge clk) begin r<=(a&b)|(~a&~b); q<=(r&a)|(~r&b); end assign y=(a&~b)|(~a&b); endmodule"""
UNSET = PLAIN.replace("r=0;", "r;").replace(" initial q=0;", "")  # ispMACH refuses start-up values
# A loadable up/down counter: its carries used to take a second pass through the array.
COUNTER = """module top(input clk,up,en,load,input [7:0] d,output reg [7:0] q); initial q=0;
always @(posedge clk) if(load) q<=d; else if(en) q<=up?q+1:q-1; endmodule"""


@unittest.skipUnless(sys.argv[0].endswith(Path(__file__).name) and any(a.startswith("--yosys") for a in sys.argv),
                     "needs --yosys")
class Builds(unittest.TestCase):
    def build(self, folder, module, source, part, mhz=None):
        """Run a driver as a user does. Returns its result, its output folder and the pins."""
        helper = test_open_pld if module is pld else test_open_xpla
        pins = helper.pinout(source, part, clocks=("clk",) if "input clk" in source else ())
        folder.mkdir(parents=True)
        (folder / "top.v").write_text(source)
        (folder / "top.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
        run = subprocess.run([sys.executable, str(Path(module.__file__)), "--yosys", TOOLS.yosys, "--device", part,
                              "--top", "top", "--source", folder / "top.v", "--pcf", folder / "top.pcf",
                              "--out", folder / "out", *(["--mhz", str(mhz)] if mhz else [])],
                             capture_output=True, text=True, timeout=60)
        return run, folder / "out"

    def summary(self, folder, *args, **more):
        run, out = self.build(folder, *args, **more)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads((out / "summary.json").read_text())
        self.assertEqual(report["sha256"], hashlib.sha256((out / "design.jed").read_bytes()).hexdigest())
        return report

    def test_data_sheet_numbers(self):
        """A plain design must show exactly the external parameters of the sheet."""
        # The 5 V parts except XC9536 reach fCNT, because the fitter uses their local feedback.
        near, plain, new = ("PD", "SU", "CNT"), ("PD", "SU", "SYSTEM"), ("PD2", "SU2", "SYSTEM")
        cases = [(pld, "XC9572-7-PC84", near), (pld, "XC95108-15-PQ100", near), (pld, "XC9536-15-VQ44", plain),
                 (pld, "XC9536XL-5-VQ44", plain), (pld, "XC95144XL-10-TQ100", plain), (pld, "XC95288XV-6-TQ144", plain),
                 (xpla, "XCR3032XL-5-VQ44", new), (xpla, "XCR3064XL-10-VQ44", new), (xpla, "XCR3384XL-7-TQ144", new)]
        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(4) as pool:
            reports = list(pool.map(lambda c: self.summary(Path(d) / c[1], c[0], PLAIN, c[1]), cases))
        for (_, part, (delay, setup, speed_name)), report in zip(cases, reports):
            with self.subTest(part):
                device, speed, _ = part.split("-")
                sheet = ct.grade(device, speed)[0]
                row = next(r for r in ct.table() if (r["device"], r["speed"]) == (device, speed))["external"]
                timing = report["timing"]
                self.assertEqual((timing["speed_grade"], timing["speed_grade_assumed"]), ("-" + speed, False))
                slew = 0 if "SLEW" not in json.dumps(timing["critical_path"] + [timing["pin_to_pin"]]) else sheet["SLEW"] / 1000
                self.assertLessEqual(abs(timing["pin_to_pin"]["ns"] - slew - row[delay] / 1000), 0.1)
                self.assertLessEqual(abs(timing["clock_to_output"]["ns"] - slew - row["CO"] / 1000), 0.1)
                self.assertLessEqual(abs(timing["input_setup"]["ns"] - row[setup] / 1000), 0.1)
                # A period cannot be shorter than two clock pulses of the published minimum width.
                limit = min(row[speed_name] / 1000, 1e6 / (2 * row["WLH"]))
                self.assertLessEqual(abs(report["estimated_mhz"] - limit), 1)
                self.assertEqual(timing["source"]["sha256"], next(
                    r for r in ct.table() if (r["device"], r["speed"]) == (device, speed))["sha256"])

    def test_better_fits(self):
        """The timing of a first fit picks another one, which passes the same image check."""
        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(4) as pool:
            hard = pool.submit(self.summary, Path(d) / "hard", pld, test_open_pld.HARD, "XC9572-TQ100")
            count = [pool.submit(self.summary, Path(d) / f"count{i}", m, COUNTER, p) for i, (m, p) in
                     enumerate(((pld, "XC9572-PC84"), (pld, "XC9572XL-VQ64"), (xpla, "XCR3064XL-VQ44")))]
            hard, count = hard.result(), [c.result() for c in count]
        self.assertTrue(any("LF " in step["delays"] for step in hard["timing"]["critical_path"]), "no local feedback")
        self.assertEqual(hard["timing"]["speed_grade"], "-15")
        self.assertTrue(hard["timing"]["speed_grade_assumed"])
        for report in count:
            row = report["timing"]["register_to_register"][0]
            self.assertEqual(row["array_passes"], 1, row)
            self.assertNotRegex(json.dumps(report["timing"]["critical_path"]), r"\$|[/\\]")

    def test_frequency_target(self):
        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(4) as pool:
            met = [pool.submit(self.summary, Path(d) / f"met{i}", m, PLAIN, p, mhz=50) for i, (m, p) in
                   enumerate(((pld, "XC9572-7-PC84"), (xpla, "XCR3064XL-7-VQ44")))]
            bad = {}
            for m, part in ((pld, "XC9572-7-PC84"), (pld, "XC9536XL-VQ44"), (xpla, "XCR3064XL-7-VQ44")):
                bad[part, "missed"] = pool.submit(self.build, Path(d) / part, m, PLAIN, part, 900), "timing target missed: clk"
                bad[part, "no clock"] = (pool.submit(self.build, Path(d) / (part + "c"), m, "module top(input a,b,output y); "
                                                     "assign y=a^b; endmodule", part, 10), "path between registers")
                bad[part, "value"] = pool.submit(self.build, Path(d) / (part + "v"), m, PLAIN, part, -3), "--mhz"
            for job in met:
                self.assertEqual(job.result()["timing"]["target_mhz"], 50)
            for case, (job, message) in bad.items():
                with self.subTest(case):
                    run, out = job.result()
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(message, run.stderr)
                    self.assertEqual([f.name for f in out.glob("*") if f.name != "yosys.log"], [])

    def test_target_does_not_change_the_image(self):
        with tempfile.TemporaryDirectory() as d:
            images = [self.summary(Path(d) / str(mhz), pld, COUNTER, "XC9572XL-VQ64", mhz=mhz)["sha256"] for mhz in (None, 20)]
        self.assertEqual(*images)

    def other(self, folder, script, part, pcf, tool, *more):
        folder.mkdir()
        (folder / "top.v").write_text(UNSET)
        (folder / "top.pcf").write_text(pcf)
        run = subprocess.run([sys.executable, str(ROOT / "scripts" / script), "--device", part, "--top", "top", "--source",
                              folder / "top.v", "--pcf", folder / "top.pcf", "--out", folder / "out", *tool, *more],
                             capture_output=True, text=True, timeout=100)
        return run, folder / "out"

    def adders(self, timing, key):
        """The I/O standard and slew adders the sheet lists apart from its external parameters."""
        return sum(ct.grade(*key)[0][n] for n in timing) / 1000

    def test_ispmach(self):
        if not TOOLS.lc4k:
            self.skipTest("needs --lc4k")
        tool = "--yosys", TOOLS.yosys, "--toolchain", TOOLS.lc4k
        pads = json.loads((Path(TOOLS.lc4k) / "pads.json").read_bytes())["LC4064x_TQFP44"]["pads"]
        ios = [p for p, k in pads.items() if k == "io"]
        pcf = "".join(f"set_io {n} {p}\n" for n, p in zip(("clk", "a", "b", "y", "q"),
                                                        [next(p for p, k in pads.items() if k == "clk")] + ios))
        with tempfile.TemporaryDirectory() as d:
            run, out = self.other(Path(d) / "a", "open_lc4k.py", "LC4064V-75T44C", pcf, tool)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads((out / "summary.json").read_text())
            run, out = self.other(Path(d) / "b", "open_lc4k.py", "LC4064V-75T44C", pcf, tool, "--mhz", "900")
            self.assertEqual(run.returncode, 1)
            self.assertIn("timing target missed", run.stderr)
            self.assertFalse((out / "design.jed").exists() or (out / "summary.json").exists())
        timing, key = report["timing"], ("LC4064V", "75")
        pads = self.adders(("LVCMOS33_in", "LVCMOS33_out", "SLEW"), key)
        self.assertAlmostEqual(timing["pin_to_pin"]["ns"] - pads, 8.0, delta=0.1)       # tPD_MC
        self.assertAlmostEqual(timing["clock_to_output"]["ns"] - pads, 4.5, delta=0.1)  # tCO
        self.assertAlmostEqual(timing["input_setup"]["ns"], 4.5, delta=0.1)             # tS
        self.assertLessEqual(report["estimated_mhz"], 169)                              # fMAX is 168 MHz

    def test_coolrunner2(self):
        if not TOOLS.openfpga:
            self.skipTest("needs --openfpga")
        tool, pcf = ("--toolchain", TOOLS.openfpga), "set_io clk P43\nset_io a P37\nset_io b P36\nset_io y P34\nset_io q P33\n"
        with tempfile.TemporaryDirectory() as d:
            run, out = self.other(Path(d) / "a", "openfpga_build.py", "XC2C32A-6-VQ44", pcf, tool)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads((out / "summary.json").read_text())
            self.assertGreater(report["estimated_mhz"], 100)
            self.assertLessEqual(report["estimated_mhz"], 201)                           # fSYSTEM1 is 200 MHz
            self.assertEqual(report["timing"]["speed_grade"], "-6")
            run, out = self.other(Path(d) / "b", "openfpga_build.py", "XC2C32A-6-VQ44", pcf, tool, "--mhz", "900")
            self.assertEqual(run.returncode, 1)
            self.assertIn("timing target missed", run.stderr)
            self.assertFalse((out / "design.jed").exists() or (out / "summary.json").exists())
            run, out = self.other(Path(d) / "c", "openfpga_build.py", "SLG46620V", "", tool, "--mhz", "10")
            self.assertEqual(run.returncode, 1)
            self.assertFalse((out / "summary.json").exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in vars(TOOLS):
        parser.add_argument("--" + name)
    found, rest = parser.parse_known_args()
    vars(TOOLS).update(vars(found))
    unittest.main(argv=[sys.argv[0], *rest])

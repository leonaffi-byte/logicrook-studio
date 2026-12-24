"""Offline decoder checks. Use --sweep CSV in Linux with the atf1508 kit."""
import csv
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "results/open-atf15"
sys.path.insert(0, str(ROOT / "scripts"))
import open_atf1508 as atf
import open_spld_timing


class Decoder(unittest.TestCase):
    def test_catalog(self):
        catalog = atf.parts()
        self.assertEqual(len(catalog), 55)
        self.assertEqual({r["package"] for r in catalog.values()},
                         {"PLCC84", "PQFP100", "PQFP160", "TQFP100"})
        for bad in ("ATF1508AS", "ATF1508BE-10JU84", "ATF1508AS-10AAU128"):
            self.assertNotIn(bad, catalog)

    def test_equations(self):
        report = "decode: DECODED\npins not covered: none\nequations:\nPIN 2 = p2;\np2 = !(p1);"
        def check(data):
            atf.check_equations(data, {2: 1}, set(), {1: 2}, 3, None)
        check(report)
        for bad in (report.replace("!", ""), report.replace("none", "p3"), report + "p3 = p1;",
                    report.replace("p2 =", "p2.oe ="), report.replace("PIN 2", "PIN 3")):
            with self.assertRaises(ValueError):
                check(bad)

    def test_extended_equations(self):
        # Verify toggle FF (.t), async reset (.ar), async preset (.ap), bidirectional (.io/.oe),
        # buried combinational helper (PINNODE nmc15), and buried register (PINNODE nmc1).
        # Variables: p1=rst (bit 0), p2=a (bit 1), p3=clk (bit 2), p4=io_pad (bit 3), p5=q (bit 4), buried=-1 (bit 5)
        full = (1 << 64) - 1
        signals = {}
        for i, v in enumerate((1, 2, 3, 4, 5, -1)):
            step = 1 << i
            pat = ((1 << step) - 1) << step
            span = 2 * step
            while span < 64:
                pat |= pat << span
                span *= 2
            signals[v] = pat
        truth = {
            4: signals[2] ^ full,                    # io pad drives ~a
            5: signals[5] ^ signals[-1] ^ signals[4],# q <= q ^ buried ^ io_pad
            -1: signals[-1] ^ signals[2],            # buried <= buried ^ a
        }
        enables = {4: signals[2]}
        resets = {-1: signals[1] ^ full}
        presets = {5: signals[1]}
        reg_clocks = {5: signals[3], -1: signals[3]}
        report = "\n".join([
            "decode: DECODED",
            "pins not covered: none",
            "equations:",
            "PIN 1 = p1;", "PIN 2 = p2;", "PIN 3 = p3;", "PIN 4 = p4;", "PIN 5 = p5;",
            "PINNODE 601 = nmc1;", "PINNODE 615 = nmc15;",
            "nmc1.t = p2;",
            "nmc1.ck = p3;",
            "nmc1.ar = !p1;",
            "nmc15 = nmc1 $ p4.io;",
            "p5.t = nmc15;",
            "p5.ck = p3;",
            "p5.ap = p1;",
            "p4 = !p2;",
            "p4.oe = p2;",
        ])
        atf.check_equations(report, truth, {5, -1}, signals, full, 3,
                            enables=enables, resets=resets, presets=presets,
                            reg_clocks=reg_clocks, buried=[-1], bidirectional={4})
        for bad in (report.replace("p5.ap = p1;", "p5.ap = !p1;"),
                    report.replace("p4.oe = p2;", "p4.oe = !p2;"),
                    report.replace("nmc1.ar = !p1;", "nmc1.ar = p1;"),
                    report.replace("p4.io", "p5.io")):
            with self.assertRaises(ValueError):
                atf.check_equations(bad, truth, {5, -1}, signals, full, 3,
                                    enables=enables, resets=resets, presets=presets,
                                    reg_clocks=reg_clocks, buried=[-1], bidirectional={4})

    def test_moved_register(self):
        """A register behind an enable from logic sits in a node of its own, and the pin repeats it."""
        # p1 clocks p2 into the register of p3. The pin drives while p2 is on.
        signals, full = {1: 0b01010101, 2: 0b00110011, 3: 0b00001111}, 255
        good = "\n".join(["decode: DECODED", "pins not covered: none", "equations:", *(f"PIN {n} = p{n};" for n in (1, 2, 3)),
                          "PINNODE 601 = nmc1;", "p3 = !(nmc1);", "p3.oe = (p2);", "nmc1.d = !(p2);", "nmc1.ck = (p1);"])

        def check(report):
            atf.check_equations(report, {3: signals[2]}, {3}, signals, full, 1, enables={3: signals[2]},
                                reg_clocks={3: signals[1]})
        check(good)
        for old, new in (("p3 = !(nmc1)", "p3 = (nmc1)"), ("p3 = !(nmc1)", "p3 = !(p2)"), ("p3 = !(nmc1)", "p3 = 'b'0"),
                         ("p3.oe = (p2)", "p3.oe = !(p2)"), ("nmc1.d = !(p2)", "nmc1.d = (p2)"),
                         ("nmc1.d = !(p2)", "nmc1.d = !(p2) & !(p3)"), ("nmc1.ck = (p1)", "nmc1.ck = !(p1)"),
                         ("nmc1.ck = (p1);", "nmc1.ck = (p1);nmc1.ar = (p2);")):
            with self.subTest(new), self.assertRaises(ValueError):
                check(good.replace(old, new))

    def test_timing(self):
        """Only the two global clock pads get the fast clock row. Wide logic adds expander delays."""
        code = "ATF1508AS-10JU84"
        row = atf.parts()[code]
        spec = open_spld_timing.SPECS["ATF1508AS", "-10"]

        def timing(*equations):
            return atf._timing(code, row, "decode: DECODED\nequations:\n" + "\n".join(equations))

        def clocked(clock):
            return timing("PIN 4 = p4;", "p4.d = (p5 & p4);", f"p4.ck = ({clock});")

        for pad in (row["clock"], atf.GCLK2["PLCC84"]):
            mhz, t = clocked(f"p{pad}")
            self.assertEqual(t["clock_to_output_ns"], spec["tco_ns"])
            self.assertLessEqual(mhz, spec["fmax_mhz"])
        for other in ("p8", f"!p{row['clock']}", f"p{row['clock']} & p8"):
            self.assertEqual(clocked(other)[1]["clock_to_output_ns"], spec["tacop_ns"])
        self.assertGreater(spec["tacop_ns"], spec["tco_ns"])

        narrow = timing("p4 = (p5) # (p6);")[1]["input_to_output_ns"]
        wide = timing("p4 = " + " # ".join(f"(p{n})" for n in range(10, 21)) + ";")[1]["input_to_output_ns"]
        self.assertEqual(narrow, spec["tpd_ns"])
        self.assertAlmostEqual(wide, spec["tpd_ns"] + 2 * spec["tpexp_ns"])
        enabled = timing("p4 = (p5);", "p4.oe = (p6);")[1]
        self.assertEqual(enabled["output_enable_ns"], spec["ten_ns"])

    def test_illegal_expressions(self):
        for expr in ("p1()", "p1 + 1", "p1 and p2", "p1 << 2"):
            with self.assertRaises(ValueError):
                atf.equation(expr, {"p1": 1, "p2": 2}, 3)


def _build_one(item):
    part, row = item
    with tempfile.TemporaryDirectory() as work:
        args = SimpleNamespace(device=part, top="top", source=[DATA / "registered.v"],
                               pcf=DATA / (row["package"].lower() + ".pcf"), out=Path(work) / "out",
                               toolchain=Path.home() / ".local/share/logicrook/atf1508",
                               yosys=None)
        r = atf.build(args)
        assert r["combinations"] == 16 and r["fuses"] == 74136 and len(r["registers"]) == 1
        return [part, r["package"], r["fuses"], r["combinations"], r["sha256"]]


FLOATING = """assign y=b?1'bz:a;
assign y=b?1'bz:a^c;
assign y=b?a:1'bz;
assign y=(b&c)?1'bz:a^b;
assign y=(b^c)?a:1'bz;
assign y=1'bz;
reg t; assign y=t; always @* case({b,c}) 2'b00:t=a; 2'b01:t=~a; default:t=1'bz; endcase
reg r; always @(posedge a) r<=c; assign y=b?1'bz:r;
reg r; always @(posedge a) r<=c; assign y=(b&c)?r:1'bz;
reg r; always @(posedge a) r<=b?1'bz:c; assign y=r;
reg q,r; always @(posedge a) begin q<=c; r<=q^b; end assign y=(b|c)?~r:1'bz;"""
BUS = """module top(input clk,a,b, input [7:0] d, output [7:0] y); reg [7:0] r; always @(posedge clk) r<=d;
assign y=(a&b)?r:8'bz; endmodule"""


def floating(job):
    """Tri-state pins with an enable from logic. The build compares value and enable over all inputs."""
    source, ports = job
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "top.v").write_text(source)
        (work / "top.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in ports.items()))
        atf.build(SimpleNamespace(device="ATF1508AS-10JU84", top="top", source=[work / "top.v"], pcf=work / "top.pcf",
                                  out=work / "out", toolchain=Path.home() / ".local/share/logicrook/atf1508", yosys=None))
        return (work / "out/design.jed").read_bytes()


def sweep(dest):
    from concurrent.futures import ThreadPoolExecutor
    items = list(atf.parts().items())
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(_build_one, items))
    assert len(rows) == len(items), len(rows)
    # Also verify expanded ATF1508 scope (GCLK1+GCLK2, GCLR, PT5 preset, inout, buried reg & helper).
    with tempfile.TemporaryDirectory() as work:
        r = atf.build(SimpleNamespace(
            device="ATF1508AS-10JU84", top="top", source=[DATA / "atf1508_rich.v"],
            pcf=DATA / "plcc84_rich.pcf", out=Path(work) / "out",
            toolchain=Path.home() / ".local/share/logicrook/atf1508", yosys=None,
        ))
        assert r["buried_registers"] == 1 and r["bidirectional"] == [10] and r["combinations"] == 4096
    one = [(f"module top(input a,b,c, output y); {text} endmodule", dict(a=4, b=5, c=6, y=8)) for text in FLOATING.splitlines()]
    wide = dict(clk=83, a=4, b=5, **{f"d[{i}]": p for i, p in enumerate((6, 8, 9, 10, 11, 12, 15, 16))},
                **{f"y[{i}]": p for i, p in enumerate((17, 18, 20, 21, 22, 24, 25, 27))})
    with ThreadPoolExecutor(max_workers=4) as pool:
        images = set(pool.map(floating, [*one, (BUS, wide)]))
    assert len(images) == len(one) + 1, "two different designs gave one image"
    with open(dest, "w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["part", "package", "fuses", "combinations", "sha256"])
        writer.writerows(rows)
    print("Checked", len(rows), "registered ATF1508 images plus rich multi-feature PLCC84 build and", len(images), "tri-state designs")


if __name__ == "__main__":
    if "--sweep" in sys.argv:
        sweep(sys.argv[sys.argv.index("--sweep") + 1])
    else:
        unittest.main()

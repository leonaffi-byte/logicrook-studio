# SPDX-License-Identifier: MPL-2.0
"""Tests for scripts/open_intel_max.py.

Set OPEN_INTEL_WORK to a folder prepared by its setup command. YOSYS can name
another Yosys. OPEN_INTEL_ALL=1 builds one image for every listed part code.
"""
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/open_intel_max.py"
WORK = os.environ.get("OPEN_INTEL_WORK")
WORKERS = max(2, min(4, (os.cpu_count() or 2) // 2))
sys.path.insert(0, str(SCRIPT.parent))
import open_intel_max as tool  # noqa: E402

MIX = """module mix(input clk, input rstn, input en, input [1:0] sel,
           output reg [5:0] n, output reg [4:0] s, output y, output reg f);
  reg [2:0] deep = 3'b101; reg slow = 0;
  always @(posedge clk or negedge rstn)
    if (!rstn) n <= 6'd9; else if (en) n <= n + 1'b1;
  always @(negedge clk or negedge rstn)
    if (!rstn) s <= 5'b00001; else s <= {s[3:0], s[4] ^ s[2]};
  always @(posedge clk) deep <= {deep[1:0], ^n};
  always @(posedge n[2]) slow <= ~slow;
  always @(posedge clk) f <= deep[2] ^ slow;
  assign y = n[sel] ^ (s > {3'b0, sel});
endmodule
"""

# Two enables: a pin, and logic with a register in it. MAX 7000 has only pins.
BUS = """module bus(input clk, input oe_n, input dir, input [1:0] d,
           inout [1:0] io, output t, output reg [1:0] seen);
  reg on = 0;
  always @(posedge clk) begin on <= dir ^ d[0]; seen <= io; end
  assign io = (on & ~d[1]) ? {d[0], seen[0]} : 2'bz;
  assign t = oe_n ? 1'bz : ^d;
endmodule
"""
BUS_PINS = BUS.replace("(on & ~d[1])", "~oe_n")

# Registers with both set and clear, and latches.
LATCH = (ROOT / "results/open-maxv/latch.v").read_text(encoding="utf-8")
# One part for each family's macrocell.
FAMILIES = ("EPM3032ATC44-10", "EPM7032LC44-15", "EPM7128EQC100-20",
            "EPM7128SLC84-7", "EPM7128AETC100-10", "EPM7512BTC144-10")


def parts():
    return tool.table(tool.PARTS)


def pinout(name):
    sys.path.insert(0, str(Path(WORK) / "max-cpld-fusemap/tools"))
    import devices
    package = devices.PACKAGES[next(
        row["pinout"] for row in parts() if row["code"] == name)]
    free = [pin for cell, pin in package["lc2pin"].items()
            if cell not in package.get("jtag_lc", ())]
    return free, package


@unittest.skipUnless(WORK, "OPEN_INTEL_WORK is not set")
class OpenIntelMax(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def build(self, source, top, pins, device, label="out", freq=None):
        verilog = self.dir / f"{label}.v"
        table = self.dir / f"{label}.pins"
        out = self.dir / f"{label}.pof"
        verilog.write_text(source)
        table.write_text("\n".join(f"{port} {pin}" for port, pin in pins))
        out.write_bytes(b"stale")
        result = subprocess.run(
            [sys.executable, SCRIPT, "build", "--work", WORK, "--device",
             device, "--top", top, "--pins", table, "--out", out, verilog,
             *(["--freq", str(freq)] if freq else [])],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return result, out

    def mix_pins(self, name, globals_=True):
        free, package = pinout(name)
        fixed = package["dedicated"]
        # Spread the outputs over the chip instead of filling one block.
        step = max(1, len(free) // 17)
        free = free[::step] + [pin for at, pin in enumerate(free) if at % step]
        ports = ["en", "sel[0]", "sel[1]", "y", "f"]
        ports += [f"n[{i}]" for i in range(6)] + [f"s[{i}]" for i in range(5)]
        head = [("clk", fixed["GCLK1"]), ("rstn", fixed["GCLRn"])] \
            if globals_ else [("clk", free.pop()), ("rstn", free.pop())]
        return head + list(zip(ports, free))

    def accept(self, result, out, still=0):
        self.assertEqual(result.returncode, 0, result.stdout)
        report = json.loads(out.with_suffix(".json").read_text())
        self.assertEqual(report["outputs"], report["outputs_toggled"] + still)
        return report

    def refuse(self, text, *args):
        result, out = self.build(*args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(text, result.stdout)
        self.assertFalse(out.exists())

    def test_devices(self):
        """Every listed device and package, or every code when asked."""
        rows = parts()
        if not os.environ.get("OPEN_INTEL_ALL"):
            rows = list({row["pinout"]: row for row in rows}.values())

        def one(row):
            return row, self.build(MIX, "mix", self.mix_pins(row["pinout"]),
                                   row["code"], row["code"])

        with ThreadPoolExecutor(WORKERS) as pool:
            done = list(pool.map(one, rows))
        for row, (result, out) in done:
            with self.subTest(row["code"]):
                self.accept(result, out)
                self.assertIn(row["code"].encode() + b"\0", out.read_bytes())
        print(f"{len(done)} parts built")

    def bus_pins(self, name):
        free, package = pinout(name)
        family = next(row["family"] for row in parts() if row["code"] == name)
        ports = ["dir", "d[0]", "d[1]", "io[0]", "io[1]", "t", "seen[0]",
                 "seen[1]"]
        step = len(free) // len(ports)
        fixed = package["dedicated"]
        pins = [("clk", fixed["GCLK1"]), ("oe_n", fixed["OE1"])]
        pins += zip(ports, free[::step])
        return BUS_PINS if family == "MAX7000" else BUS, pins

    def bus(self, name):
        source, pins = self.bus_pins(name)
        return self.build(source, "bus", pins, name, "bus_" + name)

    def test_ascending_port_numbers(self):
        # Changing only declaration order must not change which pins drive y.
        name = "EPM7128EQC100-20"
        pins = list(zip(["a[2]", "a[3]", "y"], pinout(name)[0]))
        images = []
        for i, bounds in enumerate(("[2:3]", "[3:2]")):
            text = f"module t(input {bounds} a, output y); assign y=a[2]&~a[3]; endmodule"
            result, path = self.build(text, "t", pins, name, f"bus{i}")
            self.accept(result, path)
            images.append(path.read_bytes())
        self.assertEqual(*images)

    def test_tristate(self):
        """Tri-state and bidirectional pins on every package."""
        names = sorted({row["pinout"] for row in parts()})
        with ThreadPoolExecutor(WORKERS) as pool:
            done = list(pool.map(self.bus, names))
        for name, (result, out) in zip(names, done):
            with self.subTest(name):
                self.assertEqual(self.accept(result, out)["tristate_pins"], 3)
        print(f"{len(done)} packages built")

    def latch_pins(self, name):
        free, package = pinout(name)
        ports = ["set", "clear", "en", "open", "safe", "flag"]
        ports += [f"{port}[{i}]" for port in ("d", "q", "held") for i in range(4)]
        step = max(1, len(free) // len(ports))
        free = free[::step] + [pin for at, pin in enumerate(free) if at % step]
        fixed = package["dedicated"]
        return [("clk", fixed["GCLK1"]), ("rst_n", fixed["GCLRn"]),
                *zip(ports, free)]

    def test_set_clear_and_latches(self):
        with ThreadPoolExecutor(WORKERS) as pool:
            done = list(pool.map(lambda name: self.build(
                LATCH, "latch", self.latch_pins(name), name, name), FAMILIES))
        for name, (result, out) in zip(FAMILIES, done):
            with self.subTest(name):
                report = self.accept(result, out)
                self.assertEqual(report["latches"], 5)
                self.assertEqual(report["set_and_clear_registers"], 5)

    def test_damaged_state_is_caught(self):
        """Drop each input of a clear and a preset term in turn.

        A preset term also holds the opposite of clear, or a latch's data.
        Clear wins, so losing that one input changes nothing."""
        for name in ("EPM3032ATC44-10", "EPM7032LC44-15"):
            fit, check = self.fitted(name, "latch", LATCH, self.latch_pins(name))
            import fmsim
            layout, good = fit.layout, fit.fuses()
            check(good)
            for latch in (False, True):
                node = next(node for node in fit.nodes.values() if node.latch == latch
                            and node.dual and node.clear and node.preset)
                for index, spare in ((2, 0), (4, 1)):
                    base = layout.pt_base(node.pad, index)
                    missed = 0
                    for fuse in range(base, base + layout.columns):
                        if good[fuse]:
                            continue
                        bad = list(good)
                        bad[fuse] = 1
                        try:
                            check(bad)
                            missed += 1
                        except (SystemExit, fmsim.DocGap):
                            pass
                    with self.subTest(name, latch=latch, term=index):
                        self.assertEqual(missed, spare)

    def test_state_that_cannot_start(self):
        name = "EPM3032ATC44-10"
        pins = list(zip(("a", "b", "y"), pinout(name)[0]))
        self.refuse("loop", "module t(input a, b, output y); wire w = ~(a & w) | b; "
                    "assign y = w; endmodule", "t", pins, name)

    def test_timing(self):
        name = "EPM3032ATC44-10"
        root = ROOT / "results/open-intel"
        pins = tool.read_pins(root / "ctr.tsv").items()
        source = (root / "ctr.v").read_text()
        # Random resets keep the top bit of this counter at 0.
        report = self.accept(*self.build(source, "ctr", pins, name), 1)
        time = report["timing"]
        self.assertEqual(time["status"], "estimated")
        # The published figures of this part code: tSU 6.3 and tCNT 9.7. The
        # outputs y and z pass through three macrocells of 6.7 ns each on top of
        # tCO1, which is also 6.7.
        self.assertEqual(time["register_to_register_ns"], 9.7)
        self.assertEqual(report["estimated_mhz"], 103.09)
        self.assertEqual((time["setup_ns"], time["clock_to_output_ns"]), (6.3, 26.8))
        image = report["sha256"]
        report = self.accept(*self.build(source, "ctr", pins, name, freq=100), 1)
        self.assertEqual((report["target_mhz"], report["sha256"]), (100, image))
        self.refuse("Timing target missed", source, "ctr", pins, name, "slow", 104)
        # The same die in a faster grade reaches it.
        report = self.accept(*self.build(
            source, "ctr", pins, "EPM3032ATC44-7", freq=104), 1)
        self.assertGreater(report["estimated_mhz"], 130)

    def test_one_register_meets_the_data_sheet(self):
        limits = {(row["device"], row["grade"]): row
                  for row in tool.table(tool.TIMING)}
        text = ("module t(input clk, d, output reg q = 0); "
                "always @(posedge clk) q <= d; endmodule")
        for name in ("EPM3032ATC44-10", "EPM7128SLC84-7", "EPM7512BTC144-10",
                     "EPM7128AETC100-10"):
            free, package = pinout(name)
            pins = [("clk", package["dedicated"]["GCLK1"]), *zip("dq", free)]
            row = limits[next(row["device"] for row in parts() if row["code"]
                              == name), name.rsplit("-", 1)[1]]
            with self.subTest(name):
                time = self.accept(*self.build(text, "t", pins, name))["timing"]
                self.assertAlmostEqual(time["setup_ns"], float(row["xSU"]), delta=0.11)
                self.assertAlmostEqual(time["clock_to_output_ns"],
                                       float(row["xCO1"]), delta=0.11)

    def test_timing_is_not_guessed(self):
        # The data sheet has no internal timing for these part codes.
        text = ("module t(input clk, d, output reg q = 0); "
                "always @(posedge clk) q <= d; endmodule")
        for name in ("EPM7032VLC44-12", "EPM7256SRC208-12"):
            free, package = pinout(name)
            pins = [("clk", package["dedicated"]["GCLK1"]), *zip("dq", free)]
            with self.subTest(name):
                report = self.accept(*self.build(text, "t", pins, name))
                self.assertIsNone(report["estimated_mhz"])
                self.assertIn("not analyzed", report["timing"]["status"])
                self.refuse("published timing", text, "t", pins, name, "no", 1)

    def test_product_term_clock_and_clear(self):
        for name in ("EPM3032ATC44-10", "EPM7064SLC84-5", "EPM7512BTC144-10",
                     "EPM7032LC44-15", "EPM7128EQC100-20"):
            with self.subTest(name):
                self.accept(*self.build(
                    MIX, "mix", self.mix_pins(name, False), name))

    def test_result_follows_source(self):
        name = "EPM7128SLC84-10"
        _, out = self.build(MIX, "mix", self.mix_pins(name), name)
        first = out.read_bytes()
        _, out = self.build(MIX, "mix", self.mix_pins(name), name)
        self.assertEqual(first, out.read_bytes())
        result, out = self.build(MIX.replace("s[4] ^ s[2]", "s[4] ^ s[1]"),
                                 "mix", self.mix_pins(name), name)
        self.accept(result, out)
        self.assertNotEqual(first, out.read_bytes())

    def test_refusals(self):
        name = "EPM3032ATC44-10"
        pins = self.mix_pins(name)
        jtag = pinout(name)[1]["jtag"]["TDI"]
        swap = [(port, jtag if port == "en" else pin) for port, pin in pins]
        self.refuse("reserved for JTAG", MIX, "mix", swap, name)
        self.refuse("No pin for port", MIX, "mix", pins[:-1], name)
        self.refuse("Unsupported device", MIX, "mix", pins, "EPM7032LC44-99")
        # MAX+PLUS II pin data for this package contradicts itself.
        self.refuse("Unsupported device", MIX, "mix", pins, "EPM7128BTC48-10")
        self.refuse("Unsupported device", MIX, "mix", pins, "EPM240T100C5")
        self.refuse("used twice", MIX, "mix",
                    pins[:-1] + [(pins[-1][0], pins[-2][1])], name)
        free = pinout(name)[0]
        self.refuse("active-low OE1", "module t(input a, e, output y); "
                    "assign y = e ? a : 1'bz; endmodule", "t",
                    list(zip("aey", pinout("EPM7032LC44-15")[0])),
                    "EPM7032LC44-15")
        big = ("module b(input clk, d, output q); reg [40:0] r = 0; "
               "always @(posedge clk) r <= {r[39:0], d}; "
               "assign q = r[40]; endmodule")
        self.refuse("macrocells", big, "b",
                    [("clk", "37"), ("d", free[0]), ("q", free[1])], name)

    def test_damaged_image_is_caught(self):
        """Flip used fuses one at a time. The checks must notice each."""
        sys.path.insert(0, str(Path(WORK) / "max-cpld-fusemap/tools"))
        for name in ("EPM3032ATC44-10", "EPM7064LC68-15", "EPM7128ELC84-20"):
            self.damage(name)

    def fitted(self, name, top, text, pins, expand=False, enables=False):
        """Fit a design here and return it with its image check."""
        import types
        source = self.dir / f"{name}.v"
        source.write_text(text)
        path, _ = tool.fuse_map(Path(WORK))
        import devices
        args = types.SimpleNamespace(
            device=name, top=top, yosys=os.environ.get("YOSYS", "yosys"),
            iverilog="iverilog", vvp="vvp")
        module = tool.synthesize(args, [f'read_verilog "{source}"'], self.dir, not enables, enables)
        layout, package = devices.by_part(name), devices.PACKAGES[name]
        fit = tool.Fit(layout, package, module, dict(pins), args, expand)
        fit.bonded = {int(cell) for cell in package["lc2pin"]}
        fit.jtag_pins = set(package.get("jtag", {}).values())

        def check(fuses):
            tool.verify(args, [source], self.dir, path, tool.pof(fuses, name),
                        fit, module)
        return fit, check

    def test_expanders(self):
        name = "EPM3032ATC44-10"
        free, package = pinout(name)
        design = ("module t(input [11:0] a, output y%s); "
                  "assign y=|(a[5:0]&a[11:6]); %s endmodule")
        for shared in (False, True):
            # MC16 can borrow from MC15. MC1 cannot borrow across a LAB
            # boundary, so PT0s of six occupied cells supply the same sum.
            y = package["lc2pin"]["1" if shared else "16"]
            text = design % ((",output [4:0] z", "assign z=a[4:0];")
                             if shared else ("", ""))
            ports = [f"z[{i}]" for i in range(5)] if shared else []
            ports += [f"a[{i}]" for i in range(12)]
            pins = [("y", y), *zip(ports, [pin for pin in free if pin != y])]
            report = self.accept(*self.build(text, "t", pins, name))
            self.assertEqual(report["macrocells"], 6 if shared else 2)
            self.assertEqual(report["parallel_expanders"], int(not shared))
            self.assertEqual(report["shared_expanders"], 6 if shared else 0)
            fit, check = self.fitted(name, "t", text, pins, expand=True)
            layout, good = fit.layout, fit.fuses()
            check(good)
            if shared:
                fuse = layout.pt_base(1, 1) + layout.sexp_column
                self.assertEqual(good[fuse], 0)
                self.caught("shared expander column", good, fuse, check)
            else:
                self.caught("parallel lender", good, layout.cfg_base(15) + 7, check)

    def test_full_chip(self):
        name = "EPM3032ATC44-10"
        root = ROOT / "results/open-intel"
        pins = tool.read_pins(root / "dense.tsv")
        source = (root / "dense.v").read_text()
        report = self.accept(*self.build(source, "dense", pins.items(), name))
        self.assertEqual(report["macrocells"], 28)
        self.assertEqual(report["shared_expanders"], 6)
        self.assertEqual(report["max_product_terms"], 6)
        with self.assertRaisesRegex(SystemExit, "macrocells"):
            self.fitted(name, "dense", source, pins)

    def test_three_lenders(self):
        # Force the expanded alternative. Normal area selection prefers
        # factoring this parity into two smaller functions.
        text = "module t(input [4:0] a, output y); assign y=^a; endmodule"
        for name in ("EPM3032ATC44-10", "EPM7032LC44-15", "EPM7128SLC84-10"):
            free, package = pinout(name)
            pins = [("y", package["lc2pin"]["16"])]
            pins += [(f"a[{i}]", free[i]) for i in range(5)]
            with self.subTest(name):
                fit, check = self.fitted(name, "t", text, pins, expand=True)
                self.assertEqual(set(fit.lenders), {13, 14, 15})
                self.assertEqual(fit.used, 4)
                check(fit.fuses())

    def test_clock_pairs(self):
        name = "EPM3032ATC44-10"
        pins = {"a": "37", "b": "40", "d": "42", "x": "43", "y": "44"}
        for code, pair in tool.CLOCKS.items():
            edges = [("negedge " if falling else "posedge ") +
                     ("a" if pin == "GCLK1" else "b") for pin, falling in pair]
            text = ("module t(input a,b,d,output reg x=0,output reg y=0); "
                    f"always @({edges[0]}) x<=d; always @({edges[1]}) y<=~d; endmodule")
            with self.subTest(code):
                fit, check = self.fitted(name, "t", text, pins, enables=True)
                self.assertEqual(fit.clock_code, code)
                self.assertEqual({n.line for n in fit.nodes.values()}, {0, 1})
                check(fit.fuses())

    def test_paired_interconnect(self):
        # More inputs than their direct muxes can take. Test both directions.
        for name, ports in (("EPM7128SLC84-10", "61 25 60 5 79 12"),
                            ("EPM7128SLC84-10", "61 25 60 5 79 80"),
                            ("EPM7256BTC144-10", "119 22 141 7 139")):
            pins = ports.split()
            labels = [f"a[{i}]" for i in range(len(pins) - 1)] + ["y"]
            text = (f"module t(input [{len(pins) - 2}:0] a, output y); "
                    "assign y=&a; endmodule")
            fit, check = self.fitted(name, "t", text, list(zip(labels, pins)))
            good = fit.fuses()
            check(good)
            self.assertEqual(len(fit.links), 1)
            lab, mux = next(iter(fit.links))
            layout = fit.layout
            fuse = layout.pia_base(lab, mux) + layout.pia_link["position"]
            self.caught("partner mux", good, fuse, check)

    def test_clock_enables(self):
        name = "EPM3032ATC44-10"
        free, _ = pinout(name)
        text = ("module t(input clk, en, input [3:0] d, output reg [3:0] q=0); "
                "always @(posedge clk) if (!en) q<=d; endmodule")
        pins = [("clk", "37"), ("en", "38")]
        pins += zip([f"{p}[{i}]" for p in "dq" for i in range(4)], free)
        report = self.accept(*self.build(text, "t", pins, name))
        self.assertEqual(report["clock_enables"], 4)
        fit, check = self.fitted(name, "t", text, pins, enables=True)
        good = fit.fuses()
        check(good)
        cell = next(n.pad for n in fit.nodes.values() if n.ce)
        self.caught("clock enable", good, fit.layout.cfg_base(cell) + 3, check)

    def caught(self, label, good, fuse, check):
        import fmsim
        bad = list(good)
        bad[fuse] ^= 1
        with self.subTest(label):
            with self.assertRaises((SystemExit, fmsim.DocGap)):
                check(bad)

    def damage(self, name):
        fit, check = self.fitted(name, "mix", MIX, self.mix_pins(name))
        layout, good = fit.layout, fit.fuses()
        check(good)
        node = next(node for node in fit.nodes.values()
                    if node.pad and node.register)
        cell = node.pad
        config = layout.cfg_base(cell)
        lab = layout.lab(cell)
        mux, (_, position) = next(iter(fit.muxes[lab].items()))
        if layout.pia_code_bits:
            # These muxes hold a binary number. Change its first bit.
            position = 0
        for label, fuse in (
                ("toggle", config + 8), ("invert", config + 9),
                ("combinational", config + 10),
                ("route", layout.pia_base(lab, mux) + position),
                ("pad", layout.io_base(cell) + layout.io_bits // 2)):
            self.caught(f"{name} {label}", good, fuse, check)

    def test_damaged_enable_is_caught(self):
        """The same check for the output-enable fuses."""
        for name in ("EPM3064ATC44-10", "EPM7128ELC84-20", "EPM7032LC44-15"):
            fit, check = self.fitted(name, "bus", *self.bus_pins(name))
            layout, good = fit.layout, fit.fuses()
            check(good)
            node = next(node for node in fit.nodes.values() if node.enable)
            faults = {"cell": layout.io_base(node.pad)
                      + (layout.io_fields.get("oe") or [0])[-1]}
            if not layout.oe_fixed:
                line, position = fit.lines[node.enable]
                base = layout.oe_base(line)
                faults["polarity"] = base + layout.oe_pol
                faults["source"] = base + (0 if layout.oe_code_bits
                                           else position)
            for label, fuse in faults.items():
                self.caught(f"{name} {label}", good, fuse, check)

    def test_bidirectional_rules(self):
        name = "EPM3064ATC44-10"
        free, package = pinout(name)
        pins = list(zip(("a", "e", "io", "y"), free))
        text = ("module t(input a, e, inout io, output y); "
                "assign io = {}; assign y = io ^ a; endmodule")
        # Enables of either polarity straight from an OE pin.
        fixed = [("e", package["dedicated"]["OE1"]) if port == "e"
                 else (port, pin) for port, pin in pins]
        for label, drive in enumerate(("e ? a : 1'bz", "e ? 1'bz : ~a",
                                       "a ? 1'b0 : 1'bz")):
            with self.subTest(drive):
                self.accept(*self.build(text.format(drive), "t", fixed, name,
                                        f"rule{label}"))
        # An inout that is only read is an input. Two drivers that never disagree share a pin.
        two = "e ? a : 1'bz; assign io = a ? e : 1'bz"
        for label, drive in enumerate(("1'bz", two)):
            with self.subTest(drive):
                self.accept(*self.build(text.format(drive), "t", pins, name, f"idle{label}"))
        # A bus inside the design becomes logic.
        bus = "module t(input a, e, output y); wire z; assign z = e ? a : 1'bz; assign z = e ? 1'bz : ~a; assign y = z; endmodule"
        self.accept(*self.build(bus, "t", list(zip("aey", free)), name, "bus"))
        self.refuse("always driven", text.format("a & e"), "t", pins, name)
        self.refuse("driver", text.format("e ? a : 1'bz; assign io = a ^ e"), "t", pins, name)
        # Seven different enables on a chip with six lines.
        wide = ("module t(input [6:0] a, output [6:0] y); genvar i; generate "
                "for (i = 0; i < 7; i = i + 1) assign y[i] = "
                "a[i] ? a[(i + 1) % 7] : 1'bz; endgenerate endmodule")
        ports = [f"{port}[{i}]" for port in "ay" for i in range(7)]
        self.refuse("does not fit", wide, "t", list(zip(ports, free)), name)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: MPL-2.0
"""MAX V and MAX II tests.

  test_open_maxv.py                 offline checks on the stored samples
  test_open_maxv.py --toolchain DIR also rebuild the samples and test mutants
  test_open_maxv.py --sweep DIR     build up to four designs for every accepted part
  test_open_maxv.py --fill DIR      fill the four dies and report what still routes
  test_open_maxv.py --references    download public Quartus images and check
                                    the tables against them
"""
import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "results/open-maxv"
sys.path.insert(0, str(ROOT / "scripts"))
import open_maxv as fit
import open_maxv_image as image

SAMPLES = {"5M240ZT100C5": "counter mixed crc arith latch",
           "EPM240T100C5": "counter mixed crc arith latch"}
TOOLS = None


def build(part, top, pins, out, tools, *more, source=None):
    return subprocess.run(
        [sys.executable, ROOT / "scripts/open_maxv.py", "--device", part,
         "--top", top, "--source", source or DATA / f"{top}.v", "--pins", pins,
         "--out", out, "--toolchain", tools, *more], capture_output=True, text=True)


def samples():
    for part, tops in SAMPLES.items():
        for top in tops.split():
            yield part, top, DATA / "samples" / f"{part}_{top}.pof"


class Offline(unittest.TestCase):
    def test_catalog(self):
        head, *rows = image.rows("open_maxv.tsv")
        self.assertEqual(head, ["family", "device", "part"])
        self.assertEqual(len(rows), len({row[2] for row in rows}))
        self.assertEqual(collections.Counter(row[0] for row in rows),
                         {"MAX V": 78, "MAX II": 60})
        self.assertEqual(sum(p.endswith("A5") for _, _, p in rows), 13)
        self.assertEqual(sum(p.endswith("I5") and f == "MAX II"
                             for f, _, p in rows), 14)
        # Every grade that is not C5 needs a source.
        basis = {row[0]: row[1] for row in (
            line.split("\t") for line in (DATA / "parts.tsv").read_text(
                encoding="utf-8").splitlines() if line[0] != "#")}
        self.assertEqual({row[2] for row in rows}, basis.keys() - {"part"})
        self.assertTrue(all(basis.values()))
        for family, device, part in rows:
            self.assertTrue(part.startswith(device), part)
            table = image.package(part)
            die = image.Die(table["die"])
            places = list(table["pins"].values())
            self.assertEqual(len(places), len(set(places)), part)
            self.assertTrue(all("ioc " + place in die.fuse
                                for place in places), part)

    def test_samples_decode(self):
        for part, top, path in samples():
            found, text, state = image.decode(path.read_bytes())
            self.assertEqual(found, part)
            pins = fit.read_pins(DATA / f"{top}.pins")
            busy = {pin for pin, value in state.items() if value != "input"}
            self.assertLessEqual(busy, set(pins.values()))

    def test_container(self):
        data = (DATA / "samples/5M240ZT100C5_counter.pof").read_bytes()
        part, zeros = image.read_pof(data)
        die = image.Die("240z")
        self.assertEqual(image.write_pof(die, part, zeros), data)
        for at in (3, 60, 900, len(data) - 1):
            bad = bytearray(data)
            bad[at] ^= 1
            with self.assertRaises(image.ImageError):
                image.read_pof(bytes(bad))

    def test_unknown_fuse_and_marker(self):
        die, table = image.Die("240z"), image.package("5M240ZT100C5")
        for fuse in (33, next(iter(die.base - die.at.keys()))):
            zeros = {f for f in range(die.size) if die.marker(f)} | die.base
            image.Decoder(die, table, zeros)
            with self.assertRaises(image.ImageError):
                image.Decoder(die, table, zeros - {fuse})

    def test_clear_polarity(self):
        # Pin 62 is global and pin 52 is not. Both must follow the source.
        for part in SAMPLES:
            text = image.decode(
                (DATA / f"samples/{part}_mixed.pof").read_bytes())[1]
            self.assertEqual(text.count("negedge pin33 or negedge pin62"), 3)
            self.assertEqual(text.count("posedge pin14 or posedge pin52"), 4)
            self.assertEqual(text.count("(posedge pin14) "), 3)

    def test_carry_and_enable(self):
        for part in SAMPLES:
            data = (DATA / f"samples/{part}_arith.pof").read_bytes()
            text = image.decode(data)[1]
            self.assertGreater(text.count("wire k_"), 50)
            self.assertGreater(text.count("if (pin"), 7)
            part, zeros = image.read_pof(data)
            die = image.Die(image.package(part)["die"])
            # A carry input with no cell on its left must be refused.
            edge = min((block for block in die.fuse if block.startswith("lc ")),
                       key=lambda block: [int(n) for n in block[3:].split(".")])
            bad = image.write_pof(die, part, zeros | {
                die.fuse[edge]["carry_in"], die.fuse[edge]["output_left.lut"]})
            decoder = image.Decoder(die, image.package(part),
                                    image.read_pof(bad)[1])
            with self.assertRaises(image.ImageError):
                decoder.lut(edge[3:])

    def test_rejects(self):
        counter = (DATA / "counter.pins").read_text(encoding="utf-8")
        cases = {
            "two pins": counter + "extra 90\n",
            "same pin": counter.replace("match 50", "match 2"),
            "not I/O": counter.replace("match 50", "match 1"),
        }
        with tempfile.TemporaryDirectory() as name:
            for title, text in cases.items():
                pins, out = Path(name) / "pins", Path(name) / "out"
                pins.write_text(text, encoding="utf-8")
                if TOOLS:
                    result = build("5M240ZT100C5", "counter", pins, out, TOOLS)
                    self.assertNotEqual(result.returncode, 0, title)
                    self.assertFalse(out.exists(), title)
            result = build("5M240ZT100C9", "counter", DATA / "counter.pins",
                           Path(name) / "out", TOOLS or Path(name))
            self.assertIn("Unsupported device", result.stderr)


    def test_timing_tables(self):
        """Handbook figures against each other. They come from separate tables."""
        for family, device, part in image.rows("open_maxv.tsv")[1:]:
            die = image.package(part)["die"]
            t = fit.Speed(part, die)
            tpd1, tpd2, tsu, tco = t.limits
            with self.subTest(part):
                # Shortest path through one LUT, with the local connection.
                short = t.pin + t.dl + t.lut + t.comb + t.oe + t.od
                self.assertLess(short, tpd1)
                self.assertGreater(tco, t.glob + t.ctl + t.co + t.od)
                # A 16-bit counter takes the time in the handbook.
                carry = t.co + t.local + t.lut + t.su + 15 * t.carry
                self.assertIn(carry - t.counter, range(15))  # rounded up
                self.assertGreater(t.carry, 0)

    def test_speed_grades_are_ordered(self):
        for pair in (("5M240ZT100C4", "5M240ZT100C5"),
                     ("EPM570T100C3", "EPM570T100C4"),
                     ("EPM570T100C4", "EPM570T100C5"),
                     ("5M1270ZT144C4", "5M1270ZT144C5")):
            fast, slow = (fit.Speed(p, image.package(p)["die"]) for p in pair)
            for key in ("lut", "co", "su", "pin", "od", "counter"):
                self.assertLess(getattr(fast, key), getattr(slow, key), pair)


class Tools(unittest.TestCase):
    def setUp(self):
        if not TOOLS:
            self.skipTest("needs --toolchain")

    def test_register_chains(self):
        # All 40 registers remain, but their side outputs can carry four
        # independent LUTs. Without packing the 5M40 exceeds its cell limit.
        pins = fit.read_pins(DATA / "shift.pins")
        tiny = "5M40ZE64A5"
        original = image.package(tiny)["pins"]
        for part in (tiny, "EPM240T100I5"):
            table = image.package(part)
            die = image.Die(table["die"])
            by_place = {place: pin for pin, place in table["pins"].items()}
            mapped = {k: by_place[original[p]] for k, p in pins.items()}
            with self.subTest(part), tempfile.TemporaryDirectory() as name:
                folder = Path(name)
                path, out = folder / "shift.pins", folder / "out"
                path.write_text("".join(f"{k} {p}\n" for k, p in mapped.items()))
                result = build(part, "shift", path, out, TOOLS)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads((out / "summary.json").read_text())
                self.assertEqual(report["logic_cells"], 40)
                self.assertEqual(report["paired_luts"], 4)
                self.assertEqual(report["register_chain_links"], 36)
                self.assertEqual(report["readback"]["outputs_toggled"], 5)
                # Independently rebuild and break a connection in the middle
                # of a chain, with a correct POF checksum.
                yosys = fit.find_tool(TOOLS, "yosys")
                (folder / "s.v").write_bytes((DATA / "shift.v").read_bytes())
                module = fit.synthesize(yosys, "shift", ['read_verilog -sv "../s.v"'], folder / "m")
                self.assertEqual(fit.Netlist(module, mapped, table, pack=False).size, 44)
                net = fit.Netlist(module, mapped, table)
                zeros = fit.Fit(die, table, net, 1).zeros()
                fit.prove(yosys, net, image.write_pof(die, part, zeros), folder, table)
                place = next(iter(net.paired)).place
                fuse = die.fuse["lc " + ".".join(map(str, place))]["register_chain.off"]
                self.assertNotIn(fuse, zeros)
                bad = image.write_pof(die, part, zeros | {fuse})
                with self.assertRaises((fit.FitError, image.ImageError)):
                    fit.prove(yosys, net, bad, folder, table)

    def test_rebuild(self):
        with tempfile.TemporaryDirectory() as name:
            def job(item):
                part, top, path = item
                out = Path(name) / f"{part}_{top}"
                result = build(part, top, DATA / f"{top}.pins", out, TOOLS)
                return path, out, result
            with ThreadPoolExecutor(4) as pool:
                for path, out, result in pool.map(job, samples()):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual((out / "design.pof").read_bytes(),
                                     path.read_bytes(), path.name)

    def test_timing(self):
        """Estimates exist, respect the handbook limits and act on --freq."""
        with tempfile.TemporaryDirectory() as name:
            def job(item):
                at, (part, top, more) = item
                out = Path(name) / str(at)
                return out, build(part, top, DATA / f"{top}.pins", out, TOOLS, *more)
            jobs = [("EPM240T100C5", "counter", ()),
                    ("EPM240T100C3", "counter", ()),
                    ("EPM240T100C5", "arith", ("--freq", "100")),
                    ("EPM240T100C5", "arith", ("--freq", "290"))]
            with ThreadPoolExecutor(4) as pool:
                done = list(pool.map(job, enumerate(jobs)))
            for out, result in done[:3]:
                self.assertEqual(result.returncode, 0, result.stderr)
            slow, fast, target = [json.loads((out / "summary.json").read_text())
                                  for out, _ in done[:3]]
            self.assertLess(slow["estimated_mhz"], fast["estimated_mhz"])
            self.assertLessEqual(fast["estimated_mhz"], fit.PIN_CLOCK)
            self.assertGreaterEqual(target["estimated_mhz"], 100)
            self.assertEqual(target["target_mhz"], 100)
            for report in (slow, target):
                timing = report["timing"]
                self.assertIn("MII51005", timing["source"])
                limits = fit.LIMITS["EPM240"][5]
                self.assertGreaterEqual(timing["setup_ns"], limits[2] / 1000)
                self.assertGreaterEqual(timing["clock_to_output_ns"], limits[3] / 1000)
            out, result = done[3]
            self.assertIn("Timing target missed", result.stderr)
            self.assertFalse(out.exists())

    def test_capacity(self):
        """These did not route before the placer moved cells off shared wires."""
        with ThreadPoolExecutor(2) as pool:
            for text, passed in pool.map(lambda item: fill(*item, TOOLS), (
                    ("EPM240T100C5", 60), ("EPM570T100C5", 92))):
                self.assertTrue(passed, text)

    def test_refused_state(self):
        head = "module t(input g, s, r, d, output {} q); "
        cases = {
            "A latch has no defined value": head.format("reg")
            + "initial q = 0; always @* if (g) q = d; endmodule",
            "both set and clear": head.format("reg")
            + "initial q = 0; always @(posedge g or posedge s or posedge r) "
              "if (r) q <= 0; else if (s) q <= 1; else q <= d; endmodule",
            "combinational loop": head.format("wire")
            + "assign q = ~(d & q); endmodule"}
        with tempfile.TemporaryDirectory() as name:
            pins = Path(name) / "pins"
            pins.write_text("g 12\ns 2\nr 5\nd 14\nq 16\n")
            for number, (message, text) in enumerate(cases.items()):
                source, out = Path(name) / f"{number}.v", Path(name) / "out"
                source.write_text(text)
                result = build("5M240ZT100C5", "t", pins, out, TOOLS, source=source)
                self.assertIn(message, result.stderr)
                self.assertFalse(out.exists())

    def test_mutants(self):
        """Changing any fuse that does something must fail the readback."""
        for top in ("mixed", "arith", "latch"):
            with self.subTest(top):
                self.mutate(top)

    def mutate(self, top):
        yosys = fit.find_tool(TOOLS, "yosys")
        part = "5M240ZT100C5"
        table, die = image.package(part), image.Die("240z")
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "s.sv").write_bytes((DATA / f"{top}.v").read_bytes())
            module = fit.synthesize(yosys, top, ['read_verilog -sv "../s.sv"'], folder / "m")
            netlist = fit.Netlist(module, fit.read_pins(DATA / f"{top}.pins"),
                                  table)
            zeros = fit.Fit(die, table, netlist, 1).zeros()
            data = image.write_pof(die, part, zeros)
            fit.prove(yosys, netlist, data, folder, table)
            tables, others = set(), set()
            for cell in netlist.cells:
                x, y, n = cell.place
                block, lab = die.fuse[f"lc {x}.{y}.{n}"], die.fuse[f"lab {x}.{y}"]
                if not cell.quiet:
                    tables |= {block[f"lut.{i}"] for i in range(16)}
                if cell.carry_in:
                    others.add(block["carry_in"])
                if cell.enable:
                    others |= {lab["ena1.off"], lab["ena1.invert"],
                               lab["ena1.control_3_not_2"]}
                if cell.register:
                    others |= {lab[key] for key in (
                        "clk1.invert", "clk1.control", "clk1.global0",
                        "clk1.global1")}
                if cell.clear:
                    others |= {lab["a_clr1.invert"], lab["a_clr1.off"]}
            for pin in netlist.pin.values():
                others.add(die.fuse["ioc " + table["pins"][pin]]["enable_invert"])
            for pad, _, _ in netlist.pads:
                place = table["pins"][netlist.pin[pad]]
                others.add(die.fuse["ioc " + place]["output_invert"])
            picks = sorted(others) + random.Random(3).sample(sorted(tables), 40)

            def survives(item):
                number, fuse = item
                changed = image.write_pof(die, part, zeros ^ {fuse})
                try:
                    now = image.decode(changed, "lr_split", True)
                    fit.check_state(netlist, now[2])
                    work = folder / str(number)
                    work.mkdir()
                    fit.prove(yosys, netlist, changed, work, table)
                except (fit.FitError, image.ImageError):
                    return None
                return fuse
            with ThreadPoolExecutor(4) as pool:
                left = [die.at[fuse] for fuse in
                        pool.map(survives, enumerate(picks)) if fuse]
            self.assertGreater(len(others), 40)
            self.assertEqual(left, [])


def fill(part, percent, tools, seconds=240):
    """Build rows of registers and logic that use this share of the part."""
    table = image.package(part)
    die = image.Die(table["die"])
    known = {s for inputs in die.muxes.values() for s in inputs.values()}
    clock = next(pin for pin in table["clocks"] if pin in table["pins"])
    pins = [pin for pin, place in table["pins"].items()
            if "p" + place in known and pin != clock]
    limit = int(re.match(r"(?:5M|EPM)(\d+)", part)[1])
    rows = limit * percent // 1600
    source = f"""module fill(input clk, input [7:0] d, output [7:0] q);
  reg [15:0] r [0:{rows - 1}]; integer i;
  initial for (i = 0; i < {rows}; i = i + 1) r[i] = i * 7 + 1;
  always @(posedge clk) begin
    r[0] <= {{r[{rows - 1}][14:0], r[{rows - 1}][15]}} ^ {{d, d}};
    for (i = 1; i < {rows}; i = i + 1)
      r[i] <= {{r[i-1][12:0], r[i-1][15:13]}} ^ (r[i-1] & r[i>1?i-2:{rows - 1}])
              ^ {{r[i][0], r[i][15:1]}};
  end
  assign q = r[{rows - 1}][7:0];
endmodule
"""
    ports = [f"{port}[{i}]" for port in "dq" for i in range(8)]
    with tempfile.TemporaryDirectory() as name:
        folder, start = Path(name), time.monotonic()
        (folder / "fill.v").write_text(source)
        (folder / "pins").write_text(f"clk {clock}\n" + "".join(
            f"{port} {pin}\n" for port, pin in zip(ports, pins[::len(pins) // 16])))
        command = [sys.executable, ROOT / "scripts/open_maxv.py", "--device", part,
                   "--top", "fill", "--source", folder / "fill.v", "--pins",
                   folder / "pins", "--out", folder / "out", "--toolchain", tools]
        try:
            result = subprocess.run(command, capture_output=True, text=True,
                                    timeout=seconds)
        except subprocess.TimeoutExpired:
            return f"{part} {percent} %: stopped after {seconds} s", False
        spent = f"{time.monotonic() - start:.0f} s"
        if result.returncode:
            return f"{part} {percent} %: {result.stderr[-200:].strip()} {spent}", False
        report = json.loads((folder / "out/summary.json").read_text())
        return (f"{part} {percent} %: {report['logic_cells']} of {limit} cells, "
                f"{report['estimated_mhz']} MHz, {spent}"), True


def sweep(tools):
    ports = {
        "counter": "clk rst_n en down oe match a:4 count:8 bus:4",
        "mixed": "clk slow clear set_n d one zero odd rise:4 fall:3 ring:3",
        "latch": "clk set clear en open rst_n d:4 q:4 held:4 safe flag",
        "arith": "clk rst_n en load_n add a:8 b:8 acc:8 count:12 diff:8 less "
                 "carry slow:5"}
    # arith needs 56 pins and 77 cells.
    jobs = [(row[2], top) for row in image.rows("open_maxv.tsv")[1:]
            for top in ports if top != "arith" or (
                len(image.package(row[2])["pins"]) > 60
                and not re.match("5M[48]0Z", row[2]))]

    def job(item):
        part, top = item
        table = image.package(part)
        die = image.Die(table["die"])
        known = {s for inputs in die.muxes.values() for s in inputs.values()}
        pins = [pin for pin, place in table["pins"].items()
                if "p" + place in known]
        random.Random(part + top).shuffle(pins)
        names = []
        for port in ports[top].split():
            port, _, width = port.partition(":")
            names += [f"{port}[{i}]" for i in range(int(width))] if width else [port]
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "pins"
            path.write_text("".join(f"{port} {pin}\n" for port, pin
                                    in zip(names, pins)), encoding="utf-8")
            result = build(part, top, path, Path(name) / "out", tools)
            if result.returncode:
                return item, None, result.stderr[-300:]
            return item, json.loads(
                (Path(name) / "out/summary.json").read_text()), ""
    lines, failed = ["part\tdesign\tlogic_cells\tregisters\tvectors\tsha256"
                     "\tcarry_cells\tenabled_registers\tlatches\testimated_mhz"], 0
    with ThreadPoolExecutor(4) as pool:
        for (part, top), summary, error in pool.map(job, jobs):
            if summary is None:
                failed += 1
                print("FAILED", part, top, error)
                continue
            lines.append("\t".join(map(str, (
                part, top, summary["logic_cells"], summary["registers"],
                summary["readback"]["vectors"], summary["sha256"],
                summary["carry_cells"], summary["enabled_registers"],
                summary["latches"], summary["estimated_mhz"]))))
    print(f"{len(lines) - 1} builds passed, {failed} failed")
    if not failed:
        (DATA / "sweep.tsv").write_text("\n".join(lines) + "\n",
                                        encoding="utf-8", newline="\n")
    return failed


class Probe(image.Decoder):
    """Reads single features from images that use more than the fitter does."""
    def picks(self, block, index):
        prefix = f"i{index}."
        single = [key[len(prefix):] for key in self.active.get(block, ())
                  if key.startswith(prefix) and key[len(prefix)] in "di"]
        pick = self.choice(block, prefix, "43")
        return single + ([pick] if pick else [])

    def driven(self, start):
        kind, place = start[0], start[1:]
        if kind in "cr":
            x, y, index = place.split(".")
            return len(self.picks(f"{kind}4 {x}.{y}", int(index))) == 1
        if kind == "p":
            return not self.has("ioc " + place, "input_off")
        if kind == "g":
            return not self.has("global " + place, "row.off")
        x, y, n = place.split(".")
        block = f"lc {x}.{y}.{n if kind == 'l' else int(n) // 2}"
        return any(key.startswith("lut.") for key in self.active.get(block, ())) \
            or self.has(block, "s_clr_load") \
            or not self.has(block, "register_chain.off")

    def facts(self):
        """Clocks, clears and enables that come straight from a pin."""
        found = set()

        def note(what, read):
            try:
                net = read()
            except image.ImageError:
                return
            if net and net.startswith("pin"):
                found.add(f"{what} {net}")
        for block in self.die.fuse:
            if block.startswith("ioc ") and block[4:] in self.pin:
                level = "low" if self.has(block, "enable_invert") else "high"
                note(f"enable {level}", lambda: self.pad(block[4:], "enable")[0])
            if not block.startswith("lab "):
                continue
            x, y = block[4:].split(".")
            for n, select, lines in (
                    (1, "clk1.control_0_not_1", (1, 0)),
                    (2, "clk2_a_load.control_3_not_2", (2, 3))):
                if self.has(block, f"clk{n}.control"):
                    edge = "fall" if self.has(block, f"clk{n}.invert") else "rise"
                    note(f"clock {edge}", lambda: self.control(
                        x, y, lines[self.has(block, select)]))
                clear = f"a_clr{n}."
                if not self.has(block, clear + "off") and not self.has(
                        block, clear + "global"):
                    level = "high" if self.has(block, clear + "invert") else "low"
                    note(f"clear {level}", lambda: self.control(
                        x, y, 4 + self.has(block, clear + "control_5_not_4")))
            if not self.has(block, "ena1.off"):
                level = "low" if self.has(block, "ena1.invert") else "high"
                note(f"load {level}", lambda: self.control(
                    x, y, 2 + self.has(block, "ena1.control_3_not_2")))
        return found

    def carries(self):
        """Test the carry polarity rule on each pair of neighbouring adders.

        A sum is a ^ b ^ carry, and a cell passes its carry on where a ^ b is
        1. That gives the sense of the carry on both sides of every link.
        """
        into = {block[3:] for block in self.die.fuse
                if block.startswith("lc ") and self.has(block, "carry_in")}
        sense, before = {}, {}
        for place in into:
            x, y, n = map(int, place.split("."))
            before[place] = f"{x}.{y}.{n - 1}" if n else f"{x - 1}.{y}.9"
        for place in into & set(before.values()):
            lut = [not self.has("lc " + place, f"lut.{i}") for i in range(16)]
            passes = [lut[i] != lut[i + 4] for i in range(4)]
            flips = {lut[i] for i in range(4) if passes[i]}
            sums = {lut[i + 8] ^ passes[i] for i in range(4)}
            if len(flips) == len(sums) == 1 and all(
                    lut[i + 8] != lut[i + 12] for i in range(4)):
                # Inverted sum input, inverted carry output.
                start = sums.pop()
                sense[place] = start, start ^ flips.pop() ^ 1
        links = [(sense[before[place]][1], before[place][-2:] not in (".4", ".9"),
                  sense[place][0]) for place in sense if before[place] in sense]
        good = sum(out ^ flip == into for out, flip, into in links)
        return good, len(links) - good


def references(cache):
    head, *rows = [line.split("\t") for line in
                   (DATA / "references.tsv").read_text(encoding="utf-8")
                   .splitlines() if not line.startswith("#")]
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(row):
        path = cache / f"{row[4]}.pof"
        if not path.exists():
            url = ("https://raw.githubusercontent.com/"
                   f"{row[1]}/{row[2]}/{urllib.parse.quote(row[3])}")
            data = urllib.request.urlopen(url, timeout=60).read()
            if hashlib.sha256(data).hexdigest() != row[4]:
                raise SystemExit(f"Hash changed: {url}")
            path.write_bytes(data)
        return path.read_bytes()
    dies, count, checks = {}, collections.Counter(), 0
    with ThreadPoolExecutor(4) as pool:
        images = list(pool.map(fetch, rows))
    for row, data in zip(rows, images):
        part, zeros = image.read_pof(data)
        table = image.package(part)
        die = dies.setdefault(table["die"], None) or image.Die(table["die"])
        dies[table["die"]] = die
        if die.base - zeros - die.at.keys():
            raise SystemExit(f"{row[3]}: baseline differs")
        probe = Probe(die, table, zeros)  # Stops at any unknown fuse.
        name = ("MAX II " if part[0] == "E" else "MAX V ") + table["die"]
        count[name, "images"] += 1
        for (block, index), inputs in die.muxes.items():
            picks = probe.picks(block, index)
            if len(picks) > 1:
                raise SystemExit(f"{row[3]}: {block} mux {index} has two inputs")
            if picks:
                start = inputs.get(picks[0])
                count[name, "not in the map" if start is None else
                      "driven" if probe.driven(start) else "undriven"] += 1
        good, bad = probe.carries()
        count[name, "carry links that fit"] += good
        count[name, "carry links that do not"] += bad
        facts = probe.facts()
        for want in filter(None, row[5].split(", ") if len(row) > 5 else ()):
            checks += 1
            if want not in facts:
                raise SystemExit(f"{row[3]}: expected {want}")
    for name in sorted({name for name, _ in count}):
        print(name, {key: value for (die, key), value in count.items()
                     if die == name})
    good = sum(value for (_, key), value in count.items() if key == "driven")
    bad = sum(value for (_, key), value in count.items() if key == "undriven")
    print(f"{good} of {good + bad} mapped inputs are driven. "
          f"{checks} source checks passed")
    fits, breaks = (sum(value for (_, key), value in count.items()
                        if key == f"carry links that {what}")
                    for what in ("fit", "do not"))
    print(f"{fits} of {fits + breaks} carry links follow the polarity rule")
    return bad * 500 > good or not fits or breaks * 500 > fits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--toolchain", type=Path)
    parser.add_argument("--sweep", type=Path)
    parser.add_argument("--fill", type=Path)
    parser.add_argument("--references", type=Path, nargs="?", const=Path(
        tempfile.gettempdir()) / "open-maxv-references")
    args, rest = parser.parse_known_args()
    if args.sweep:
        raise SystemExit(sweep(args.sweep.resolve()))
    if args.fill:
        jobs = [("EPM240T100C5", 60), ("EPM240T100C5", 70), ("EPM570T100C5", 80),
                ("EPM570T100C5", 95), ("EPM1270T144C5", 60), ("EPM2210F256C5", 50)]
        with ThreadPoolExecutor(3) as pool:
            done = list(pool.map(lambda job: fill(*job, args.fill.resolve()), jobs))
        print("\n".join(text for text, _ in done))
        raise SystemExit(not all(passed for _, passed in done))
    if args.references:
        raise SystemExit(references(args.references))
    TOOLS = args.toolchain and args.toolchain.resolve()
    unittest.main(argv=[sys.argv[0], *rest])

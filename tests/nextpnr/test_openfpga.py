"""Offline guard rails for the two OpenFPGA implementations."""
from concurrent.futures import ThreadPoolExecutor
import copy
import csv
import hashlib
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
# Set OPENFPGA_TOOLCHAIN to test another prefix.
TOOLS = Path(os.environ.get("OPENFPGA_TOOLCHAIN", Path.home() / ".local/share/logicrook/openfpga-r3"))
DESIGNS = {
    "reset": ("input clk,rst,d,output reg q,output n);always @(posedge clk or negedge rst) "
              "if(!rst) q<=0;else q<=d;assign n=~q;", "clk rst d q n"),
    "preset": ("input clk,set,d,output reg q);initial q=1;always @(negedge clk or posedge set) "
               "if(set) q<=1;else q<=~d;", "clk set d q"),
    "ascending": ("input [2:3] a,output [0:1] y);assign y[0]=a[2]^a[3];assign y[1]=~a[2];",
                  "a[2] a[3] y[0] y[1]"),
    "counter": ("input clk,output reg [4:0] q);initial q=21;always @(posedge clk) q<=q+1;",
                "clk q[0] q[1] q[2] q[3] q[4]"),
    "shift": ("input clk,d,output y);reg [2:0] s=0;always @(posedge clk) s<={s[1:0],d};assign y=s[2];",
              "clk d y"),
    "enable": ("input clk,en,d,output reg q);always @(posedge clk) if(en) q<=d;", "clk en d q"),
    "latch": ("input g,d,output reg q);always @* if(g) q=d;", "g d q"),
    "registered_enable": ("input d, en, clk, inout q, output r); reg oe=0; always @(posedge clk) oe<=en; "
                          "assign q=oe?d:1'bz; assign r=q;", "d en clk q r"),
    "vector_io": ("input [1:0] d, input en, inout [1:0] q, output [1:0] r); "
                  "assign q=en?d:2'bzz; assign r=q;", "d[0] d[1] en q[0] q[1] r[0] r[1]"),
    "active_low": ("input d, en, inout q, output r); assign q=!en?d:1'bz; assign r=q;", "d en r q"),
    "tri_output": ("input d, en, output q); assign q=en?d:1'bz;", "d en q"),
    "logic": ("input a,b,c,d,output y,z);assign y=(a&b)|(c&d)|(a&d);assign z=~(a^b^c);", "a b c d y z"),
}
SAMPLES = ("SLG46140V SLG46620V SLG46621V XC2C32A-6-VQ44 XC2C64-5-VQ100 XC2C128-6-CP132 "
           "XC2C256-7-TQ144 XC2C384-7-FT256 XC2C512-7-FG324").split()
sys.path.insert(0, str(ROOT / "scripts"))
import openfpga_build as fpga
import openfpga_verify as verify
import openfpga_tables as tables


class TestOpenFPGA(unittest.TestCase):
    def test_complete_sweeps(self):
        catalog = dict(fpga.parts())
        self.assertEqual(len(catalog), 103)
        for name in ("registered", "xor", "bidirectional"):
            with (ROOT / f"results/openfpga/{name}.csv").open() as f:
                builds = list(csv.DictReader(f))
            expected = set(catalog)
            self.assertEqual({r["part"] for r in builds}, expected)
            self.assertEqual(len(builds), len(expected))
            for r in builds:
                self.assertGreater(int(r["bytes"]), 1000)
                self.assertEqual(r["equivalence"], "proved")
                self.assertRegex(r["sha256"], r"^[a-f0-9]{64}$")
                ports = ["a", "b", "y"] + (["clk"] if name == "registered" else [])
                if name == "bidirectional":
                    ports = ["data", "enable", "pad", "sampled"]
                    if "IPAD0" in catalog[r["part"]].values():
                        self.assertEqual(catalog[r["part"]][r["data"]], "IPAD0")
                fpga.constraints("\n".join(f"set_io {p} {r[p]}" for p in ports), catalog[r["part"]])

    def test_exact_targets(self):
        catalog = dict(fpga.parts())
        self.assertEqual(len(list(fpga.parts())), len(catalog))
        self.assertEqual(sum(k.startswith("XA") for k in catalog), 16)
        self.assertEqual(sum("-CV" in k for k in catalog), 6)
        self.assertEqual(sum("-DI" in k for k in catalog), 16)
        self.assertEqual(sum("IPAD0" in pads.values() for pads in catalog.values()), 22)
        for part, pins in catalog.items():
            self.assertEqual(len(set(pins.values())), len(pins), part)
        self.assertEqual(catalog["XA2C32A-7-VQ44"], catalog["XC2C32A-4-VQ44"])
        self.assertEqual(catalog["XA2C32A-6-VQ44"]["P18"], "IPAD0")
        self.assertEqual(catalog["XC2C32A-4-CV64"]["D6"], "IPAD0")
        for bad in ("XA2C32A-4-VQ44", "XA2C128-7-TQ144", "XC2C32A-7-VQ44",
                    "XC2C512-7-DI288", "XC2C32-3-PC44", "XA2C384-10-DI288"):
            self.assertNotIn(bad, catalog)
        patch = (ROOT / "lib/openfpga/slg46140.patch").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(patch + bytes.fromhex(tables.PARTS_DIGEST)).hexdigest(), fpga.PATCH)

    def test_pins(self):
        pins = dict(fpga.parts())["SLG46621V"]
        for line in ("", "set_io a P1", "set_io a P14", "set_io a P11", "set_io a P21",
                     "set_io a P3\nset_io b p3", "set_io a P3\nset_io a P4",
                     "set_io a P3 ; exec", "set_loc a P3"):
            with self.assertRaises(ValueError):
                fpga.constraints(line, pins)
        self.assertEqual(fpga.constraints("set_io led[1] p3 # test", pins), {"led[1]": "P3"})

    def test_bind(self):
        cells = {"x": dict(type="GP_IBUF", connections={"IN": [2]}),
                 "y": dict(type="GP_OBUF", connections={"OUT": [3]})}
        ports = {"a": dict(direction="input", bits=[2]), "z": dict(direction="output", bits=[3])}
        data = {"modules": {"top": dict(ports=ports, cells=cells)}}
        pins = dict(fpga.parts())["SLG46620V"]
        for io in ({"a": "P3"}, {"a": "P3", "z": "P2"}, {"a": "P3", "z": "P4", "q": "P5"}):
            with self.assertRaises(ValueError):
                fpga.bind(copy.deepcopy(data), "top", True, io, pins)
        io = {"a": "P2", "z": "P4"}
        self.assertEqual(fpga.bind(copy.deepcopy(data), "top", True, io, pins)[0], {"x": "P2", "y": "P4"})
        ports["z"]["direction"] = "inout"
        with self.assertRaises(ValueError):
            fpga.bind(data, "top", True, io, pins)

    def test_jed_wrong_device_and_active_outputs(self):
        raw = b"\x02QF12278*\nN DEVICE XC2C32A-6-VQ44*\n\x030000\n"
        decoded = ("device type: XC2C32A\ndevice speed grade: 6\ndevice package: VQ44\n\n"
                   "I/O configuration for FB1_1\noutput mode: push-pull\n\n"
                   "I/O configuration for FB1_2\noutput mode: disabled\nZIA driven from: input pad\n\n")
        check = lambda a, b: fpga.check_jed("XC2C32A-6-VQ44", a, b, {"FB1_1"}, {"FB1_2"})
        check(raw, decoded)
        for a, b in [(raw[:-2], decoded), (raw.replace(b"VQ44", b"PC44"), decoded),
                     (raw, decoded.replace("disabled", "push-pull")),
                     (raw, decoded.replace("input pad", "disabled")),
                     (raw, decoded.replace("FB1_1", "FB2_1"))]:
            with self.assertRaises(ValueError):
                check(a, b)

    def test_greenpak_wrong_placement_and_corrupt_bits(self):
        raw = b"index value comment\n" + b"".join(f"{i} 0 //\n".encode() for i in range(1024))
        log = "Target device: SLG46140V\n| xin | P4 |\nWriting final bitstream"
        check = lambda data, text: fpga.check_green("SLG46140V", data, text, {"xin": "P4"})
        check(raw, log)
        for data, text in [(raw, log.replace("P4", "P3")), (raw, log.replace("46140", "46620")),
                           (raw[:-12], log), (raw.replace(b"888 0", b"888 2"), log),
                           (raw.replace(b"888 0", b"887 0"), log)]:
            with self.assertRaises(ValueError):
                check(data, text)


    def test_datasheet_flipflop(self):
        """Hand-written SLG46140 bits: PIN3 clock, PIN4 data, DFF5 nQ on PIN5."""
        bits = [0] * 1024

        def put(output, net):
            for i in range(6):
                bits[6 * output + i] = net >> i & 1
        for output, net in ((37, 63), (38, 24), (39, 23), (48, 17), (49, 63), (63, 63)):
            put(output, net)

        def decode():
            raw = "index value comment\n" + "".join(f"{i} {b} //\n" for i, b in enumerate(bits))
            return verify.GreenPak("SLG46140V", raw.encode()).verilog({"P3": False, "P4": False, "P5": True})
        self.assertRegex(decode(), r"always @\(posedge n0_c\) n0_q <= P4;")
        self.assertIn("assign P5 = ~n0;", decode())
        put(63, 47)  # upstream missed bit 382, which left the ADC enabled
        with self.assertRaises(ValueError):
            decode()


@unittest.skipUnless((TOOLS / "openfpga_verify.py").exists(), "needs a prefix from setup_openfpga.py")
class TestToolchain(unittest.TestCase):
    def test_equivalence(self):
        def run(case):
            part, name = case
            body, ports = DESIGNS[name]
            pads = [p for p in dict(fpga.parts())[part] if p != "P2"]
            if part in fpga.GREEN and name in ("registered_enable", "vector_io", "active_low"):
                pads = ["P3", "P4", "P6", "P5", "P7", "P9", "P10"]
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                (tmp / "top.v").write_text(f"module top({body}endmodule\n")
                (tmp / "pins").write_text("".join(f"set_io {n} {p}\n" for n, p in zip(ports.split(), pads)))
                try:
                    return case, fpga.build(part, "top", [tmp / "top.v"], tmp / "pins", tmp / "out",
                                            TOOLS)["equivalence"]
                except ValueError as e:
                    return case, str(e)[-300:]
        with ThreadPoolExecutor(min(8, os.cpu_count())) as pool:
            for case, result in pool.map(run, [(p, d) for p in SAMPLES for d in DESIGNS]):
                with self.subTest(case=case):
                    self.assertEqual(result, "proved")

    def test_automatic_pin_table(self):
        db = tables.database(TOOLS / "coolrunner2.txt")
        self.assertEqual(tables.pin_table(db), (ROOT / "lib/coolrunner2.tsv").read_text())

    def test_tristate_faults(self):
        db = (TOOLS / "coolrunner2.txt").read_text()
        source = ROOT / "results/openfpga/bidirectional.v"
        for part in ("XA2C32A-7-VQ44", "SLG46140V", "SLG46620V"):
            pads = ["P3", "P4", "P5", "P6"] if part in fpga.GREEN else ["P18", "P1", "P2", "P3"]
            loc = dict(zip(("data", "enable", "pad", "sampled"), pads))
            pins = {p: p in pads[2:] for p in pads}
            with self.subTest(part=part), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                (tmp / "pins").write_text("".join(f"set_io {k} {v}\n" for k, v in loc.items()))
                report = fpga.build(part, "top", [source], tmp / "pins", tmp / "out", TOOLS)
                self.assertEqual(report["tristate_pins"], [loc["pad"]])
                self.assertEqual(report["equivalence"], "proved")
                raw = (tmp / "out" / report["image"]).read_bytes()
                # Isolate enable polarity, output data, and released-pad readback faults.
                for before, after in (("enable ?", "!enable ?"), ("? data", "? ~data"), ("sampled = pad", "sampled = data")):
                    (tmp / "bad.v").write_text(source.read_text().replace(before, after))
                    with self.assertRaisesRegex(ValueError, "differs from the source"):
                        verify.verify(part, raw, pins, loc, [tmp / "bad.v"], "top", shutil.which("yosys"), db)
                with self.assertRaisesRegex(ValueError, "decoded output enables"):
                    verify.verify(part, raw, pins, loc, [source], "top", shutil.which("yosys"), db, tristate=[])
                if part in fpga.GREEN:
                    # Disconnect the routed enable at its six matrix selector bits.
                    reader = verify.GreenPak(part, raw)
                    x, _, _, enable, _ = reader.pins[loc["pad"]]
                    index = reader.base[x] + 6 * enable
                    lines = raw.splitlines(keepends=True)
                    for i in range(index, index + 6):
                        lines[i + 1] = re.sub(rb"^(\d+\s+)[01]", rb"\g<1>0", lines[i + 1])
                    with self.assertRaisesRegex(ValueError, "wrong output enable"):
                        verify.verify(part, b"".join(lines), pins, loc, [source], "top", shutil.which("yosys"), db)
                else:
                    # Physical die compatibility does not imply grade or package compatibility.
                    for wrong in ("XA2C32A-4-VQ44", "XA2C32A-7-CV64", "XC2C32A-7-VQ44"):
                        path = tmp / "bad.jed"
                        path.write_bytes(raw.replace(part.encode(), wrong.encode()))
                        result = subprocess.run([TOOLS / "xc2jedroundtrip", path], capture_output=True, timeout=10)
                        self.assertNotEqual(result.returncode, 0, wrong)
                # P18 is a dedicated input. P6 is fixed-direction on both GreenPAKs.
                other = "data" if part.startswith("XA") else "sampled"
                loc["pad"], loc[other] = loc[other], loc["pad"]
                (tmp / "pins").write_text("".join(f"set_io {k} {v}\n" for k, v in loc.items()))
                with self.assertRaisesRegex(ValueError, "input only|no programmable output enable"):
                    fpga.build(part, "top", [source], tmp / "pins", tmp / "bad", TOOLS)
                self.assertFalse((tmp / "bad" / report["image"]).exists())

    def test_corrupt_images_are_rejected(self):
        """Change one used logic bit at a time. The proof must fail each time."""
        source = ROOT / "results/openfpga/registered.v"
        db = (TOOLS / "coolrunner2.txt").read_text()
        for part, pads in (("XC2C32A-6-VQ44", "P1 P2 P3 P5"), ("SLG46140V", "P3 P4 P5 P6")):
            loc = dict(zip(("a", "b", "y", "clk"), pads.split()))
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                (tmp / "pins").write_text("".join(f"set_io {k} {v}\n" for k, v in loc.items()))
                report = fpga.build(part, "top", [source], tmp / "pins", tmp / "out", TOOLS)
                raw = (tmp / "out" / report["image"]).read_bytes()
            pins = {p: p == loc["y"] for p in loc.values()}

            def check(data):
                return verify.verify(part, data, pins, loc, [source], "top", shutil.which("yosys"), db)
            self.assertEqual(check(raw), "proved")
            if part.startswith("SLG"):
                # Routing, analog enables and logic cells. Other bits set analog and pad options.
                used = [m.start(1) for m in re.finditer(rb"(?m)^\d+\s+(1)\s+//", raw)
                        if int(raw[raw.rfind(b"\n", 0, m.start()) + 1:].split()[0]) in {*range(396), *range(848, 951)}]
            else:
                # Every connected product term input in the AND arrays.
                used = [line.start(1) + i for line in re.finditer(rb"(?m)^L\d+ ([01]{80})\*", raw)
                        for i, bit in enumerate(line[1]) if bit == 48]
            self.assertGreater(len(used), 3)
            caught = 0
            for at in used:
                bad = raw[:at] + (b"1" if raw[at:at + 1] == b"0" else b"0") + raw[at + 1:]
                try:
                    caught += check(bad) != "proved"
                except ValueError:
                    caught += 1
            self.assertEqual(caught, len(used), part)


if __name__ == "__main__":
    unittest.main()

"""Offline tests (using synthetic fake executables) and opt-in real ISE builds.

IMPORTANT DISTINCTION:
- Offline tests in `IseCatalogAndParsersTest` and `IseOfflineFakePipelineTest`
  exercise CLI parsing, catalog rules, UCF checks, command generation, report
  validation, and failure handling using synthetic offline fake executables.
  They DO NOT verify real Xilinx ISE binaries or hardware bitstreams.
- Opt-in real vendor tests in `IseRealToolchainTest` run ONLY when `ISE_BIN`
  points to an actual user-installed Xilinx ISE binary directory.
"""
import csv
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_ise as bridge


VERILOG_TOP = """module top(input clk, output [1:0] led);
reg [23:0] count = 0;
always @(posedge clk) count <= count + 24'd1;
assign led = count[23:22];
endmodule
"""

VHDL_HELPER = """library ieee;
use ieee.std_logic_1164.all;
entity helper is
  port (a : in std_logic; y : out std_logic);
end entity;
architecture rtl of helper is
begin
  y <= a;
end architecture;
"""

SAMPLE_UCF = """# Sample UCF with clock period and bus pins
NET "clk" LOC = "P56" | IOSTANDARD = LVCMOS33;
NET "clk" TNM_NET = "clk";
TIMESPEC "TS_clk" = PERIOD "clk" 20 ns HIGH 50%;
NET "led<0>" LOC = "P134" | IOSTANDARD = LVCMOS33;
NET "led[1]" LOC = "P133" | IOSTANDARD = LVCMOS33;
"""

# Fake ISE executable script used strictly for offline pipeline command/validation tests.
FAKE_ISE_TOOL_PY = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import struct
import sys

TOOL = sys.argv[1]
ARGS = sys.argv[2:]
MODE = os.environ.get("FAKE_ISE_MODE", "ok")
LOG_PATH = Path(os.environ["FAKE_ISE_INVOCATIONS"])


def build_bit(design_name: str, part_field: str, sync: bytes = b"\xaa\x99\x55\x66", bad_len: bool = False) -> bytes:
    def tlv(key: str, val: str) -> bytes:
        raw = val.encode("ascii") + b"\x00"
        return key.encode("ascii") + struct.pack(">H", len(raw)) + raw

    header = b"\x00\x09\x0f\xf0\x0f\xf0\x0f\xf0\x0f\xf0\x00\x00\x01"
    header += tlv("a", design_name)
    header += tlv("b", part_field)
    header += tlv("c", "2026/12/24")
    header += tlv("d", "00:30:00")
    payload = b"\xff\xff\xff\xff" + sync + b"\x20\x00\x00\x00" * 16
    declared_len = len(payload) + 4 if bad_len else len(payload)
    return header + b"e" + struct.pack(">I", declared_len) + payload


def parse_part(part_arg: str):
    dev, speed, pkg = part_arg.split("-")
    return dev.lower(), pkg.lower(), f"-{speed.lower()}"


record = {"tool": TOOL, "argv": ARGS}
if TOOL == "xst":
    record["xst_text"] = Path("design.xst").read_text(encoding="ascii")
    record["prj_text"] = Path("design.prj").read_text(encoding="ascii")
with LOG_PATH.open("a", encoding="utf-8") as fp:
    fp.write(json.dumps(record) + "\n")

if TOOL == "xst":
    if MODE == "xst_fail":
        Path("design.syr").write_text("ERROR:HDLCompiler:806 - Syntax error\nNumber of errors   :    1\n", encoding="ascii")
        sys.exit(1)
    Path("design.ngc").write_bytes(b"FAKE_NGC_NETLIST")
    Path("design.syr").write_text(
        "Release 14.7 - xst (offline fake)\nNumber of errors   :    0 (   0 filtered)\nNumber of warnings :    0\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "ngdbuild":
    if MODE == "ngdbuild_fail":
        Path("design.bld").write_text("ERROR:ConstraintSystem:59 - Bad NET\nNumber of errors:     1\n", encoding="ascii")
        sys.exit(1)
    p_idx = ARGS.index("-p")
    Path(".fake_part").write_text(ARGS[p_idx + 1], encoding="ascii")
    Path("design.ngd").write_bytes(b"FAKE_NGD_DB")
    Path("design.bld").write_text(
        "Release 14.7 ngdbuild (offline fake)\nNGDBUILD Design Results Summary:\n  Number of errors:     0\n  Number of warnings:   0\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "map":
    p_idx = ARGS.index("-p")
    dev, pkg, spd = parse_part(ARGS[p_idx + 1])
    if MODE == "map_wrong_part":
        dev = "xc6slx45"
    iob_count = 4 if MODE == "map_extra_iob" else 3
    Path("design_map.ncd").write_bytes(b"FAKE_MAP_NCD")
    Path("design.pcf").write_text("SCHEMATIC START;\nCOMP \"clk\" LOCATE = SITE \"P56\" LEVEL 1;\nSCHEMATIC END;\n", encoding="ascii")
    Path("design_map.mrp").write_text(
        f"Release 14.7 Map (offline fake)\n"
        f"Target Device  : {dev}\n"
        f"Target Package : {pkg}\n"
        f"Target Speed   : {spd}\n"
        f"Design Summary\n"
        f"Number of errors:      0\n"
        f"Number of bonded IOBs:                         {iob_count} out of     102    2%\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "par":
    Path("design.ncd").write_bytes(b"FAKE_PAR_NCD")
    if MODE == "par_unrouted":
        Path("design.par").write_text(
            "WARNING:Par:100 - Design is not completely routed.\nNumber of Unrouted : 1\n",
            encoding="ascii",
        )
        Path("design.unroutes").write_text("led<0> is not routed\n", encoding="ascii")
    else:
        Path("design.par").write_text(
            "Release 14.7 par (offline fake)\nAll signals are completely routed.\nNumber of Unrouted : 0\n",
            encoding="ascii",
        )
        Path("design.unroutes").write_text("All signals are completely routed.\n", encoding="ascii")

    pin0 = "P99" if MODE == "par_pin_mismatch" else "P134"
    c0 = "UNPLACED" if MODE == "par_unconstrained" else "LOCATED"
    iostd0 = "LVCMOS25" if MODE == "par_iostd_mismatch" else "LVCMOS33"
    Path("design_pad.csv").write_text(
        "Release 14.7 - Par (offline fake)\n"
        "Pinout Report\n\n"
        "Pin Number,Signal Name,Pin Usage,Pin Name,Direction,IO Standard,IO Bank Number,Drive (mA),Slew Rate,Termination,IOB Delay,Voltage,Constraint,DCI Value,IO Register,Signal Integrity\n"
        "P1,,VCCINT,VCCINT,,,,,,,,,,,,\n"
        f"P56,clk,IOB,IO_L1P_GCLK,INPUT,LVCMOS33,0,,,,NONE,,LOCATED,,,\n"
        f"{pin0},led<0>,IOB,IO_L2P,OUTPUT,{iostd0},0,12,SLOW,NONE,,{''},{c0},,,\n"
        "P133,led<1>,IOB,IO_L2N,OUTPUT,LVCMOS33,0,12,SLOW,NONE,,,LOCATED,,,\n"
        "P140,,UNUSED,IO_L3P,,,,,,,,,,,,\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "trce":
    dev, pkg, spd = parse_part(Path(".fake_part").read_text(encoding="ascii").strip())
    if MODE == "trce_timing_fail":
        Path("design.twr").write_text(
            f"Device,package,speed:     {dev},{pkg},{spd}\n"
            "Timing summary:\n"
            "Timing errors: 2  Score: 1250\n"
            "1 constraint not met.\n",
            encoding="ascii",
        )
        sys.exit(0)
    Path("design.twr").write_text(
        f"Release 14.7 Trace (offline fake)\n"
        f"Device,package,speed:     {dev},{pkg},{spd}\n"
        "Timing summary:\n"
        "Timing errors: 0  Score: 0  (Setup/Max: 0, Hold: 0)\n"
        "All constraints were met.\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "bitgen":
    dev, pkg, _spd = parse_part(Path(".fake_part").read_text(encoding="ascii").strip())
    if MODE == "bitgen_drc_fail":
        Path("design.bgn").write_text(
            "ERROR:PhysDesignRules:10 - Unconnected pin\nDRC detected 1 errors and 0 warnings.\n",
            encoding="ascii",
        )
        Path("design.bit").write_bytes(build_bit("design.ncd", f"{dev[2:]}{pkg}"))
        sys.exit(0)

    part_field = f"{dev[2:]}{pkg}"
    sync = b"\xaa\x99\x55\x66"
    bad_len = False
    if MODE == "bit_wrong_part":
        part_field = "6slx45fgg484"
    elif MODE == "bit_no_sync":
        sync = b"\x00\x00\x00\x00"
    elif MODE == "bit_bad_len":
        bad_len = True

    Path("design.bgn").write_text(
        "Release 14.7 - Bitgen (offline fake)\n"
        "Running DRC.\n"
        "DRC detected 0 errors and 0 warnings.\n"
        "Creating bit map...\n"
        "Saving bit stream in \"design.bit\".\n",
        encoding="ascii",
    )
    Path("design.bit").write_bytes(build_bit("design.ncd;UserID=0xFFFFFFFF", part_field, sync=sync, bad_len=bad_len))
    sys.exit(0)

sys.exit(2)
'''


def create_fake_ise_bin(bin_dir: Path, skip_tool: str | None = None) -> None:
    """Create offline fake ISE tool wrappers (NOT real Xilinx ISE executables)."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    driver = bin_dir / "_fake_ise_driver.py"
    driver.write_text(FAKE_ISE_TOOL_PY, encoding="utf-8")
    for tool in bridge.REQUIRED_TOOLS:
        if tool == skip_tool:
            continue
        if os.name == "nt":
            wrapper = bin_dir / f"{tool}.cmd"
            wrapper.write_text(
                f'@echo off\r\n"{sys.executable}" "{driver}" {tool} %*\r\n',
                encoding="ascii",
            )
        else:
            wrapper = bin_dir / tool
            wrapper.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "{driver}" {tool} "$@"\n',
                encoding="ascii",
            )
            wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class IseCatalogAndParsersTest(unittest.TestCase):
    def test_catalog_consistency_with_synth_xilinx(self):
        ise_rows = bridge.load_ise_catalog()
        xilinx_families = bridge.load_xilinx_families()

        self.assertEqual(len(ise_rows), 101)
        # Every ISE catalog device must exist in lib/synth_xilinx.tsv with identical family.
        for dev, row in ise_rows.items():
            self.assertIn(dev, xilinx_families)
            self.assertEqual(row["family"], xilinx_families[dev])

        # Every device in lib/synth_xilinx.tsv must be cleanly classified: ISE, Vivado, or pre-ISE-11.
        for dev, fam in xilinx_families.items():
            if dev in ise_rows:
                self.assertNotIn(fam, bridge.VIVADO_FAMILIES)
                self.assertNotIn(fam, bridge.PRE_ISE11_FAMILIES)
            else:
                self.assertTrue(
                    fam in bridge.VIVADO_FAMILIES or fam in bridge.PRE_ISE11_FAMILIES,
                    f"Unclassified family {fam!r} for {dev}",
                )

    def test_valid_full_ise_parts_all_spellings_and_families(self):
        cases = [
            ("xc6slx9-2-tqg144", "Spartan-6", "xc6slx9-2-tqg144", "spartan6"),
            ("XC6SLX9-TQG144-2", "Spartan-6", "xc6slx9-2-tqg144", "spartan6"),
            ("xc6slx9tqg144-2", "Spartan-6", "xc6slx9-2-tqg144", "spartan6"),
            ("xc6slx25t-3-fgg484", "Spartan-6", "xc6slx25t-3-fgg484", "spartan6"),
            ("xc6vlx75t-1-ff484", "Virtex-6", "xc6vlx75t-1-ff484", "virtex6"),
            ("xc6vcx130t-2-ff784", "Virtex-6", "xc6vcx130t-2-ff784", "virtex6"),
            ("xc5vlx50-1-ff676", "Virtex-5", "xc5vlx50-1-ff676", "virtex5"),
            ("xc4vlx25-10-ff668", "Virtex-4", "xc4vlx25-10-ff668", "virtex4"),
            ("xc3sd1800a-4-fg676", "Spartan-3A DSP", "xc3sd1800a-4-fg676", "spartan3adsp"),
            ("xc3s50a-4-vq100", "Spartan-3A", "xc3s50a-4-vq100", "spartan3a"),
            ("xc3s200an-4-ftg256", "Spartan-3AN", "xc3s200an-4-ftg256", "spartan3a"),
            ("xc3s500e-4-fg320", "Spartan-3E", "xc3s500e-4-fg320", "spartan3e"),
            ("xc3s200-4-ft256", "Spartan-3", "xc3s200-4-ft256", "spartan3"),
            ("xc3s1000l-4-fg320", "Spartan-3L", "xc3s1000l-4-fg320", "spartan3"),
        ]
        for raw, fam, canonical, arch in cases:
            with self.subTest(raw=raw):
                part = bridge.parse_ise_part(raw)
                self.assertEqual(part.family, fam)
                self.assertEqual(part.canonical, canonical)
                self.assertEqual(part.ise_arch, arch)

    def test_explicit_refusals(self):
        refused = [
            # Bare devices (missing package/speed)
            ("XC6SLX9", "not a full ISE part"),
            ("xc3s500e", "not a full ISE part"),
            # Vivado / 7-series / UltraScale / UltraScale+
            ("xc7vx485t-2-ffg1761", "Vivado"),
            ("XC7V585T", "Vivado"),
            ("xcku040-2-ffva1156", "Vivado"),
            ("xcsu10p-2-sbvb625", "Vivado"),
            ("xczu7ev-2-ffvc1156", "Vivado"),
            # Pre-ISE-11 legacy families dropped after ISE 10.1
            ("xc2vp30-6-ff896", "ISE 10.1"),
            ("xc2v1000-4-fg456", "ISE 10.1"),
            ("xcv1000e-6-bg560", "ISE 10.1"),
            ("xc2s200e-6-pq208", "ISE 10.1"),
            ("xcv300-4-pq240", "ISE 10.1"),
            ("xc2s50-5-tq144", "ISE 10.1"),
            # Wrong speed grade for family
            ("xc4vlx25-2-ff668", "Speed grade"),
            ("xc6slx9-4-tqg144", "Speed grade"),
            # Wrong package prefix for family
            ("xc6slx9-2-zz999", "Package prefix"),
            # Malformed / injection attempts
            ("xc6slx9-2-tqg144;exit", "Invalid ISE part"),
            ("xc6slx9-2", "missing a package"),
            ("notadevice-2-tqg144", "Unsupported or unknown"),
        ]
        for raw, needle in refused:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    bridge.parse_ise_part(raw)
                self.assertIn(needle, str(ctx.exception))

    def test_ucf_parsing_and_refusals(self):
        parsed = bridge.parse_ucf(SAMPLE_UCF)
        self.assertEqual(parsed.pins, {"clk": "P56", "led<0>": "P134", "led<1>": "P133"})
        self.assertTrue(parsed.has_timespec)
        self.assertEqual(parsed.iostandards["clk"], "LVCMOS33")

        bad_ucfs = [
            "# only comment\n",
            'NET "clk" IOSTANDARD = LVCMOS33;\n',
            'NET "clk" LOC = "P56"\n',  # missing semicolon
            'NET "clk" LOC = "P56";\nNET "clk" LOC = "P57";\n',  # duplicate net
            'NET "a" LOC = "P56";\nNET "b" LOC = "P56";\n',  # duplicate pin
            'NET "a" LOC = "BAD_PIN!";\n',  # illegal pin token
            'BOGUS_DIRECTIVE foo;\n',
        ]
        for text in bad_ucfs:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    bridge.parse_ucf(text)

    def test_bitstream_header_unit_validation(self):
        part = bridge.parse_ise_part("xc6slx9-2-tqg144")
        with self.assertRaises(ValueError):
            bridge.parse_and_validate_bitstream(b"", part)
        with self.assertRaises(ValueError):
            bridge.parse_and_validate_bitstream(b"\x00" * 64, part)
        # Valid header but missing field 'd'
        def tlv(k, v):
            raw = v.encode("ascii") + b"\x00"
            return k.encode("ascii") + struct.pack(">H", len(raw)) + raw
        missing_d = (
            bridge.BIT_HEADER_MAGIC
            + tlv("a", "design.ncd")
            + tlv("b", "6slx9tqg144")
            + tlv("c", "2026/12/24")
            + b"e" + struct.pack(">I", 8) + b"\xff\xff\xff\xff\xaa\x99\x55\x66"
        )
        with self.assertRaises(ValueError):
            bridge.parse_and_validate_bitstream(missing_d, part)

    def test_unconstrained_timing_ucf_warns_clearly(self):
        ucf_no_ts = (
            'NET "clk" LOC = "P56";\n'
            'NET "led<0>" LOC = "P134";\n'
            'NET "led<1>" LOC = "P133";\n'
        )
        parsed = bridge.parse_ucf(ucf_no_ts)
        self.assertFalse(parsed.has_timespec)
        part = bridge.parse_ise_part("xc6slx9-2-tqg144")
        twr_no_ts = (
            "Device,package,speed: xc6slx9,tqg144,-2\n"
            "Timing summary:\n"
            "Timing errors: 0  Score: 0\n"
            "0 constraints\n"
        )
        info = bridge.validate_twr(twr_no_ts, part, parsed)
        self.assertEqual(info["timing_errors"], 0)
        self.assertFalse(info["all_constraints_met"])
        # Same report MUST fail if UCF declared a TIMESPEC
        with self.assertRaises(ValueError):
            bridge.validate_twr(twr_no_ts, part, bridge.parse_ucf(SAMPLE_UCF))


class IseOfflineFakePipelineTest(unittest.TestCase):
    """End-to-end offline tests using synthetic fake executables (NOT real ISE builds)."""

    def _run_cli(
        self,
        root: Path,
        bin_dir: Path,
        device: str = "xc6slx9-2-tqg144",
        sources: list[Path] | None = None,
        ucf_text: str = SAMPLE_UCF,
        mode: str = "ok",
        effort: str = "high",
    ) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
        if sources is None:
            src = root / "top design.v"
            src.write_text(VERILOG_TOP, encoding="ascii")
            sources = [src]
        ucf = root / "pins.ucf"
        ucf.write_text(ucf_text, encoding="ascii")
        out = root / "out"
        inv_log = root / "invocations.jsonl"
        env = os.environ.copy()
        env["FAKE_ISE_MODE"] = mode
        env["FAKE_ISE_INVOCATIONS"] = str(inv_log)
        cmd = [
            sys.executable,
            str(ROOT / "scripts" / "build_ise.py"),
            "--device",
            device,
            "--top",
            "top",
            "--ucf",
            str(ucf),
            "--out",
            str(out),
            "--ise-bin",
            str(bin_dir),
            "--effort",
            effort,
        ]
        for s in sources:
            cmd.extend(["--source", str(s)])
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        return proc, out, inv_log

    def test_successful_offline_fake_pipeline_and_command_generation(self):
        for device in [
            "xc6slx9-2-tqg144",
            "xc3s500e-4-fg320",
            "xc4vlx25-10-ff668",
            "xc5vlx50-1-ff676",
            "xc6vlx75t-1-ff484",
        ]:
            with self.subTest(device=device), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bin_dir = root / "fake_ise_bin"
                create_fake_ise_bin(bin_dir)
                src_v = root / "top.v"
                src_v.write_text(VERILOG_TOP, encoding="ascii")
                src_vhd = root / "helper.vhd"
                src_vhd.write_text(VHDL_HELPER, encoding="ascii")

                proc, out, inv_log = self._run_cli(root, bin_dir, device=device, sources=[src_v, src_vhd])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("Unverified Xilinx ISE bitstream", proc.stdout)
                self.assertTrue((out / "design.bit").is_file())
                self.assertGreater((out / "design.bit").stat().st_size, 64)

                summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["status"], "unverified")
                self.assertFalse(summary["verified_on_hardware"])
                self.assertEqual(summary["canonical_part"], device)

                invocations = [json.loads(line) for line in inv_log.read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r["tool"] for r in invocations], list(bridge.REQUIRED_TOOLS))

                # Check XST script & project ordering (Verilog + VHDL in order)
                self.assertIn('verilog work "input0.v"', invocations[0]["prj_text"])
                self.assertIn('vhdl work "input1.vhd"', invocations[0]["prj_text"])
                self.assertIn(f"-p {device}", invocations[0]["xst_text"])
                self.assertIn("-top top", invocations[0]["xst_text"])

                # Check downstream CLI arguments match UG628
                self.assertEqual(
                    invocations[1]["argv"],
                    ["-dd", "_ngo", "-nt", "timestamp", "-uc", "design.ucf", "-p", device, "design.ngc", "design.ngd"],
                )
                self.assertEqual(
                    invocations[2]["argv"],
                    ["-p", device, "-w", "-ol", "high", "-o", "design_map.ncd", "design.ngd", "design.pcf"],
                )
                self.assertEqual(
                    invocations[3]["argv"],
                    ["-w", "-ol", "high", "design_map.ncd", "design.ncd", "design.pcf"],
                )
                self.assertEqual(
                    invocations[4]["argv"],
                    ["-v", "3", "-o", "design.twr", "design.ncd", "design.pcf"],
                )
                self.assertEqual(
                    invocations[5]["argv"],
                    ["-w", "design.ncd", "design.bit", "design.pcf"],
                )

    def test_refuses_systemverilog_and_missing_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "fake_ise_bin"
            create_fake_ise_bin(bin_dir)
            sv = root / "top.sv"
            sv.write_text(VERILOG_TOP, encoding="ascii")
            proc, out, _ = self._run_cli(root, bin_dir, sources=[sv])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SystemVerilog", proc.stderr)
            self.assertFalse(out.exists())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "incomplete_bin"
            create_fake_ise_bin(bin_dir, skip_tool="bitgen")
            proc, out, _ = self._run_cli(root, bin_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("bitgen", proc.stderr)
            self.assertFalse(out.exists())

    def test_existing_output_dir_and_old_bitstream_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "fake_ise_bin"
            create_fake_ise_bin(bin_dir)
            out = root / "out"
            out.mkdir()
            old_bit = out / "design.bit"
            old_bit.write_bytes(b"STALE_BITSTREAM")

            proc, _, _ = self._run_cli(root, bin_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("already exists", proc.stderr)
            self.assertEqual(old_bit.read_bytes(), b"STALE_BITSTREAM")
            self.assertFalse((out / "build.log").exists())

    def test_realistic_pipeline_failure_modes_never_export_bitstream(self):
        cases = [
            ("xst_fail", "ISE stage 'xst' failed"),
            ("ngdbuild_fail", "ISE stage 'ngdbuild' failed"),
            ("map_wrong_part", "MAP target mismatch"),
            ("map_extra_iob", "Bonded IOB count"),
            ("par_unrouted", "unrouted"),
            ("par_pin_mismatch", "do not match UCF LOC constraints"),
            ("par_unconstrained", "instead of 'LOCATED'"),
            ("par_iostd_mismatch", "IOSTANDARD mismatch"),
            ("trce_timing_fail", "TRACE timing analysis failed"),
            ("bitgen_drc_fail", "BitGen DRC failed"),
            ("bit_wrong_part", "Bitstream header part mismatch"),
            ("bit_no_sync", "sync word 0xAA995566"),
            ("bit_bad_len", "payload length mismatch"),
        ]
        for mode, expected_err in cases:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bin_dir = root / "fake_ise_bin"
                create_fake_ise_bin(bin_dir)
                proc, out, _ = self._run_cli(root, bin_dir, mode=mode)
                self.assertNotEqual(proc.returncode, 0, f"mode {mode} unexpectedly succeeded")
                self.assertIn(expected_err, proc.stderr)
                self.assertFalse(
                    (out / "design.bit").exists(),
                    f"design.bit must NOT be exported when failure mode {mode} triggers",
                )


class IseRealToolchainTest(unittest.TestCase):
    """Opt-in real Xilinx ISE 14.7 build tests (skipped unless ISE_BIN is set)."""

    @unittest.skipUnless(os.environ.get("ISE_BIN"), "set ISE_BIN to opt into real Xilinx ISE builds")
    def test_real_spartan6_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "top.v"
            src.write_text(VERILOG_TOP, encoding="ascii")
            ucf = root / "pins.ucf"
            ucf.write_text(SAMPLE_UCF, encoding="ascii")
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "build_ise.py"),
                    "--ise-bin",
                    os.environ["ISE_BIN"],
                    "--device",
                    "xc6slx9-2-tqg144",
                    "--top",
                    "top",
                    "--source",
                    str(src),
                    "--ucf",
                    str(ucf),
                    "--out",
                    str(out),
                ],
                capture_output=True,
                text=True,
            )
            if proc.returncode != 0:
                log = out / "build.log"
                tail = log.read_text(errors="replace")[-2000:] if log.exists() else ""
                self.fail(proc.stderr + "\n" + tail)
            self.assertTrue((out / "design.bit").is_file())
            self.assertGreater((out / "design.bit").stat().st_size, 0)
            self.assertIn("Unverified", proc.stdout)


if __name__ == "__main__":
    unittest.main()

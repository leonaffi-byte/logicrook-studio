"""Offline tests (using synthetic fake executables) and opt-in real ISE 10.1 builds.

IMPORTANT DISTINCTION:
- Offline tests in `Ise10CatalogAndParsersTest` and `Ise10OfflineFakePipelineTest`
  exercise CLI parsing, catalog partitioning, UCF checks, ISE 10.1 command
  generation, release-version gating, report validation, and failure handling
  using synthetic offline fake executables. They DO NOT verify real Xilinx ISE
  10.1 binaries or hardware bitstreams.
- Opt-in real vendor tests in `Ise10RealToolchainTest` run ONLY when `ISE10_BIN`
  points to an actual user-installed Xilinx ISE 10.1 binary directory.
"""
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
import build_ise
import build_ise10 as bridge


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

SAMPLE_UCF = """# Sample ISE 10.1 UCF with clock period and bus pins
NET "clk" LOC = "P56" | IOSTANDARD = LVTTL;
NET "clk" TNM_NET = "clk";
TIMESPEC "TS_clk" = PERIOD "clk" 20 ns HIGH 50%;
NET "led<0>" LOC = "P134" | IOSTANDARD = LVTTL;
NET "led[1]" LOC = "P133" | IOSTANDARD = LVTTL;
"""

# Fake ISE 10.1 executable script used strictly for offline pipeline command/validation tests.
FAKE_ISE10_TOOL_PY = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import struct
import sys

TOOL = sys.argv[1]
ARGS = sys.argv[2:]
MODE = os.environ.get("FAKE_ISE10_MODE", "ok")
RELEASE = os.environ.get("FAKE_ISE10_RELEASE", "10.1.03")
LOG_PATH = Path(os.environ["FAKE_ISE10_INVOCATIONS"])


def build_bit(design_name: str, part_field: str, sync: bytes = b"\xaa\x99\x55\x66", bad_len: bool = False) -> bytes:
    def tlv(key: str, val: str) -> bytes:
        raw = val.encode("ascii") + b"\x00"
        return key.encode("ascii") + struct.pack(">H", len(raw)) + raw

    header = b"\x00\x09\x0f\xf0\x0f\xf0\x0f\xf0\x0f\xf0\x00\x00\x01"
    header += tlv("a", design_name)
    header += tlv("b", part_field)
    header += tlv("c", "2026/12/24")
    header += tlv("d", "00:35:00")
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
        Path("design.syr").write_text(
            f"Release {RELEASE} - xst (offline fake)\nERROR:HDLCompilers:26 - Syntax error\nNumber of errors   :    1\n",
            encoding="ascii",
        )
        sys.exit(1)
    Path("design.ngc").write_bytes(b"FAKE_NGC_NETLIST")
    banner = "" if MODE == "missing_release" else f"Release {RELEASE} - xst (offline fake)\n"
    Path("design.syr").write_text(
        f"{banner}Number of errors   :    0 (   0 filtered)\nNumber of warnings :    0\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "ngdbuild":
    if MODE == "ngdbuild_fail":
        Path("design.bld").write_text(
            f"Release {RELEASE} ngdbuild (offline fake)\nERROR:ConstraintSystem:59 - Bad NET\nNumber of errors:     1\n",
            encoding="ascii",
        )
        sys.exit(1)
    p_idx = ARGS.index("-p")
    Path(".fake_part").write_text(ARGS[p_idx + 1], encoding="ascii")
    Path("design.ngd").write_bytes(b"FAKE_NGD_DB")
    Path("design.bld").write_text(
        f"Release {RELEASE} ngdbuild (offline fake)\nNGDBUILD Design Results Summary:\n  Number of errors:     0\n  Number of warnings:   0\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "map":
    # In real ISE 10.1, `map -ol` without `-timing` is invalid, and `-timing` is
    # unsupported on Virtex / Virtex-E / Spartan-II / Spartan-IIE. Reject if passed.
    if "-ol" in ARGS or "-timing" in ARGS:
        sys.stderr.write("ERROR:Map: unsupported -ol/-timing switch on legacy ISE 10.1 flow\n")
        sys.exit(1)
    p_idx = ARGS.index("-p")
    dev, pkg, spd = parse_part(ARGS[p_idx + 1])
    if MODE == "map_wrong_part":
        dev = "xc2vp100"
    iob_count = 4 if MODE == "map_extra_iob" else 3
    # Emulate real ISE 10.1 wording difference: Virtex/Spartan-II use External IOBs, Virtex-II uses bonded IOBs.
    iob_label = "Number of bonded IOBs" if dev.startswith("xc2v") else "Number of External IOBs"
    Path("design_map.ncd").write_bytes(b"FAKE_MAP_NCD")
    Path("design.pcf").write_text("SCHEMATIC START;\nCOMP \"clk\" LOCATE = SITE \"P56\" LEVEL 1;\nSCHEMATIC END;\n", encoding="ascii")
    Path("design_map.mrp").write_text(
        f"Release {RELEASE} Map (offline fake)\n"
        f"Target Device  : {dev}\n"
        f"Target Package : {pkg}\n"
        f"Target Speed   : {spd}\n"
        f"Design Summary\n"
        f"Number of errors:      0\n"
        f"{iob_label}:                         {iob_count} out of      92    3%\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "par":
    Path("design.ncd").write_bytes(b"FAKE_PAR_NCD")
    if MODE == "par_unrouted":
        Path("design.par").write_text(
            f"Release {RELEASE} par (offline fake)\nWARNING:Par:100 - Design is not completely routed.\nNumber of Unrouted : 1\n",
            encoding="ascii",
        )
        Path("design.unroutes").write_text("led<0> is not routed\n", encoding="ascii")
    else:
        Path("design.par").write_text(
            f"Release {RELEASE} par (offline fake)\nAll signals are completely routed.\nNumber of Unrouted : 0\n",
            encoding="ascii",
        )
        Path("design.unroutes").write_text("All signals are completely routed.\n", encoding="ascii")

    pin0 = "P99" if MODE == "par_pin_mismatch" else "P134"
    c0 = "UNPLACED" if MODE == "par_unconstrained" else "LOCATED"
    iostd0 = "LVCMOS25" if MODE == "par_iostd_mismatch" else "LVTTL"
    Path("design_pad.csv").write_text(
        f"Release {RELEASE} - Par (offline fake)\n"
        "Pinout Report\n\n"
        "Pin Number,Signal Name,Pin Usage,Pin Name,Direction,IO Standard,IO Bank Number,Drive (mA),Slew Rate,Termination,IOB Delay,Voltage,Constraint,DCI Value,IO Register,Signal Integrity\n"
        "P1,,VCCINT,VCCINT,,,,,,,,,,,,\n"
        f"P56,clk,IOB,GCK0,INPUT,LVTTL,0,,,,NONE,,LOCATED,,,\n"
        f"{pin0},led<0>,IOB,IO_L2P,OUTPUT,{iostd0},0,12,SLOW,NONE,,{''},{c0},,,\n"
        "P133,led<1>,IOB,IO_L2N,OUTPUT,LVTTL,0,12,SLOW,NONE,,,LOCATED,,,\n"
        "P140,,UNUSED,IO_L3P,,,,,,,,,,,,\n",
        encoding="ascii",
    )
    sys.exit(0)

if TOOL == "trce":
    dev, pkg, spd = parse_part(Path(".fake_part").read_text(encoding="ascii").strip())
    if MODE == "trce_timing_fail":
        Path("design.twr").write_text(
            f"Release {RELEASE} Trace (offline fake)\n"
            f"Device,package,speed:     {dev},{pkg},{spd}\n"
            "Timing summary:\n"
            "Timing errors: 2  Score: 1250\n"
            "1 constraint not met.\n",
            encoding="ascii",
        )
        sys.exit(0)
    Path("design.twr").write_text(
        f"Release {RELEASE} Trace (offline fake)\n"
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
            f"Release {RELEASE} - Bitgen (offline fake)\n"
            "ERROR:PhysDesignRules:10 - Unconnected pin\n"
            "DRC detected 1 errors and 0 warnings.\n",
            encoding="ascii",
        )
        Path("design.bit").write_bytes(build_bit("design.ncd", f"{dev[2:]}{pkg}"))
        sys.exit(0)

    part_field = f"{dev[2:]}{pkg}"
    sync = b"\xaa\x99\x55\x66"
    bad_len = False
    if MODE == "bit_wrong_part":
        part_field = "2vp100ff1704"
    elif MODE == "bit_no_sync":
        sync = b"\x00\x00\x00\x00"
    elif MODE == "bit_bad_len":
        bad_len = True

    Path("design.bgn").write_text(
        f"Release {RELEASE} - Bitgen (offline fake)\n"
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


def create_fake_ise10_bin(bin_dir: Path, skip_tool: str | None = None) -> None:
    """Create offline fake ISE 10.1 tool wrappers (NOT real Xilinx ISE executables)."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    driver = bin_dir / "_fake_ise10_driver.py"
    driver.write_text(FAKE_ISE10_TOOL_PY, encoding="utf-8")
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


class Ise10CatalogAndParsersTest(unittest.TestCase):
    def test_catalog_exact_partition_with_ise14_and_synth_xilinx(self):
        ise10_rows = bridge.load_ise10_catalog()
        ise14_rows = build_ise.load_ise_catalog()
        xilinx_families = build_ise.load_xilinx_families()

        self.assertEqual(len(ise10_rows), 57)
        self.assertTrue(set(ise10_rows).isdisjoint(ise14_rows))

        family_counts: dict[str, int] = {}
        for dev, row in ise10_rows.items():
            self.assertIn(dev, xilinx_families)
            self.assertEqual(row["family"], xilinx_families[dev])
            self.assertIn(row["family"], bridge.PRE_ISE11_FAMILIES)
            family_counts[row["family"]] = family_counts.get(row["family"], 0) + 1

        self.assertEqual(
            family_counts,
            {
                "Virtex-II Pro": 11,
                "Virtex-II": 11,
                "Virtex-E": 13,
                "Spartan-IIE": 7,
                "Virtex": 9,
                "Spartan-II": 6,
            },
        )

        # Every device in lib/synth_xilinx.tsv is cleanly partitioned into ISE 10.1 (57), ISE 14.7 (101), or Vivado (106).
        vivado_count = 0
        for dev, fam in xilinx_families.items():
            if fam in bridge.PRE_ISE11_FAMILIES:
                self.assertIn(dev, ise10_rows)
            elif fam in bridge.VIVADO_FAMILIES:
                vivado_count += 1
            else:
                self.assertIn(dev, ise14_rows)
        self.assertEqual(len(ise10_rows) + len(ise14_rows) + vivado_count, len(xilinx_families))

    def test_valid_full_ise10_parts_all_spellings_and_families(self):
        cases = [
            ("xc2vp30-6-ff896", "Virtex-II Pro", "xc2vp30-6-ff896", "virtex2p"),
            ("XC2VP30-FF896-6", "Virtex-II Pro", "xc2vp30-6-ff896", "virtex2p"),
            ("xc2vp30ff896-6", "Virtex-II Pro", "xc2vp30-6-ff896", "virtex2p"),
            ("xc2vpx20-6-ff896", "Virtex-II Pro", "xc2vpx20-6-ff896", "virtex2p"),
            ("xc2vpx70-7-ff1704", "Virtex-II Pro", "xc2vpx70-7-ff1704", "virtex2p"),
            ("xc2v1000-4-fg456", "Virtex-II", "xc2v1000-4-fg456", "virtex2"),
            ("xcv1000e-6-bg560", "Virtex-E", "xcv1000e-6-bg560", "virtexe"),
            ("xcv405e-6-bg560", "Virtex-E", "xcv405e-6-bg560", "virtexe"),
            ("xcv812e-8-fg900", "Virtex-E", "xcv812e-8-fg900", "virtexe"),
            ("xc2s200e-6-pq208", "Spartan-IIE", "xc2s200e-6-pq208", "spartan2e"),
            ("xcv300-4-pq240", "Virtex", "xcv300-4-pq240", "virtex"),
            ("xc2s50-5-tq144", "Spartan-II", "xc2s50-5-tq144", "spartan2"),
            ("xc2s15vq100-5", "Spartan-II", "xc2s15-5-vq100", "spartan2"),
        ]
        for raw, fam, canonical, arch in cases:
            with self.subTest(raw=raw):
                part = bridge.parse_ise10_part(raw)
                self.assertEqual(part.family, fam)
                self.assertEqual(part.canonical, canonical)
                self.assertEqual(part.ise_arch, arch)

    def test_explicit_refusals(self):
        refused = [
            # Bare pre-ISE-11 devices (missing package/speed)
            ("XC2S50", "not a full ISE 10.1 part"),
            ("xc2vp30", "not a full ISE 10.1 part"),
            ("xcv300", "not a full ISE 10.1 part"),
            # ISE 14.7 families (must use build_ise.py, not build_ise10.py)
            ("xc6slx9-2-tqg144", "ISE 14.7"),
            ("XC6SLX9", "ISE 14.7"),
            ("xc6vlx75t-1-ff484", "ISE 14.7"),
            ("xc5vlx50-1-ff676", "ISE 14.7"),
            ("xc4vlx25-10-ff668", "ISE 14.7"),
            ("xc3s500e-4-fg320", "ISE 14.7"),
            ("xc3s200-4-ft256", "ISE 14.7"),
            # Vivado families
            ("xc7vx485t-2-ffg1761", "Vivado"),
            ("XC7V585T", "Vivado"),
            ("xcku040-2-ffva1156", "Vivado"),
            ("xczu7ev-2-ffvc1156", "Vivado"),
            # Wrong speed grades for legacy families
            ("xc2s50-4-tq144", "Speed grade"),
            ("xc2s200e-5-pq208", "Speed grade"),
            ("xcv300-8-pq240", "Speed grade"),
            ("xc2vp30-4-ff896", "Speed grade"),
            ("xc2v1000-7-fg456", "Speed grade"),
            # Wrong package prefixes
            ("xc2s50-5-ff896", "Package prefix"),
            ("xcv405e-6-pq240", "Package prefix"),
            ("xc2vpx20-6-fg456", "Package prefix"),
            # Malformed / injection / unknown
            ("xc2s50-5-tq144;exit", "Invalid ISE part"),
            ("xc2s50-5", "missing a package"),
            ("notadevice-5-tq144", "Unsupported or unknown"),
        ]
        for raw, needle in refused:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    bridge.parse_ise10_part(raw)
                self.assertIn(needle, str(ctx.exception))

    def test_release_guard_and_mrp_iob_variants(self):
        self.assertEqual(bridge.validate_ise10_release("Release 10.1.03 - xst\n", "xst"), "10.1.03")
        self.assertEqual(bridge.validate_ise10_release("Release 10.1 - map\n", "map"), "10.1")

        with self.assertRaises(ValueError) as ctx:
            bridge.validate_ise10_release("Release 14.7 - xst\n", "xst")
        self.assertIn("Release 14.7", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            bridge.validate_ise10_release("No release banner here\n", "xst")
        self.assertIn("missing", str(ctx.exception))

        part_s2 = bridge.parse_ise10_part("xc2s50-5-tq144")
        mrp_ext = (
            "Release 10.1.03 Map\n"
            "Target Device  : xc2s50\n"
            "Target Package : tq144\n"
            "Target Speed   : -5\n"
            "Number of errors: 0\n"
            "Number of External IOBs: 3 out of 92 3%\n"
        )
        info = bridge.validate_ise10_mrp(mrp_ext, part_s2, 3)
        self.assertEqual(info["bonded_iobs"], "3")

        part_v2p = bridge.parse_ise10_part("xc2vp30-6-ff896")
        mrp_bonded = (
            "Release 10.1.03 Map\n"
            "Target Device  : xc2vp30\n"
            "Target Package : ff896\n"
            "Target Speed   : -6\n"
            "Number of errors: 0\n"
            "Number of bonded IOBs: 3 out of 556 1%\n"
        )
        info2 = bridge.validate_ise10_mrp(mrp_bonded, part_v2p, 3)
        self.assertEqual(info2["bonded_iobs"], "3")

    def test_bitstream_header_validation_legacy_parts(self):
        def make_bit(part_field: str) -> bytes:
            def tlv(k: str, v: str) -> bytes:
                raw = v.encode("ascii") + b"\x00"
                return k.encode("ascii") + struct.pack(">H", len(raw)) + raw

            payload = b"\xff\xff\xff\xff" + bridge.BIT_SYNC_WORD + b"\x20\x00\x00\x00" * 8
            return (
                bridge.BIT_HEADER_MAGIC
                + tlv("a", "design.ncd")
                + tlv("b", part_field)
                + tlv("c", "2026/12/24")
                + tlv("d", "00:35:00")
                + b"e"
                + struct.pack(">I", len(payload))
                + payload
            )

        for raw_part, expected_b in [
            ("xc2s50-5-tq144", "2s50tq144"),
            ("xc2s200e-6-pq208", "2s200epq208"),
            ("xcv300-4-pq240", "v300pq240"),
            ("xcv1000e-6-bg560", "v1000ebg560"),
            ("xc2v1000-4-fg456", "2v1000fg456"),
            ("xc2vp30-6-ff896", "2vp30ff896"),
        ]:
            with self.subTest(part=raw_part):
                part = bridge.parse_ise10_part(raw_part)
                parsed = build_ise.parse_and_validate_bitstream(make_bit(expected_b), part)
                self.assertEqual(parsed["bit_part"], expected_b)


class Ise10OfflineFakePipelineTest(unittest.TestCase):
    """End-to-end offline tests using synthetic fake executables (NOT real ISE 10.1 builds)."""

    def _run_cli(
        self,
        root: Path,
        bin_dir: Path,
        device: str = "xc2s50-5-tq144",
        sources: list[Path] | None = None,
        ucf_text: str = SAMPLE_UCF,
        mode: str = "ok",
        release: str = "10.1.03",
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
        env["FAKE_ISE10_MODE"] = mode
        env["FAKE_ISE10_RELEASE"] = release
        env["FAKE_ISE10_INVOCATIONS"] = str(inv_log)
        cmd = [
            sys.executable,
            str(ROOT / "scripts" / "build_ise10.py"),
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

    def test_successful_offline_fake_pipeline_all_six_families(self):
        for device in [
            "xc2vp30-6-ff896",
            "xc2v1000-4-fg456",
            "xcv1000e-6-bg560",
            "xc2s200e-6-pq208",
            "xcv300-4-pq240",
            "xc2s50-5-tq144",
        ]:
            with self.subTest(device=device), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bin_dir = root / "fake_ise10_bin"
                create_fake_ise10_bin(bin_dir)
                src_v = root / "top.v"
                src_v.write_text(VERILOG_TOP, encoding="ascii")
                src_vhd = root / "helper.vhd"
                src_vhd.write_text(VHDL_HELPER, encoding="ascii")

                proc, out, inv_log = self._run_cli(root, bin_dir, device=device, sources=[src_v, src_vhd])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("Experimental unverified Xilinx ISE 10.1 bitstream", proc.stdout)
                self.assertTrue((out / "design.bit").is_file())
                self.assertGreater((out / "design.bit").stat().st_size, 64)

                summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary["status"], "experimental-unverified")
                self.assertTrue(summary["experimental"])
                self.assertFalse(summary["verified_on_hardware"])
                self.assertEqual(summary["toolchain"], "xilinx-ise-10.1")
                self.assertEqual(summary["ise_release"], "10.1.03")
                self.assertEqual(summary["canonical_part"], device)

                invocations = [json.loads(line) for line in inv_log.read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r["tool"] for r in invocations], list(bridge.REQUIRED_TOOLS))

                # Check XST script & project ordering (Verilog + VHDL in order)
                self.assertIn('verilog work "input0.v"', invocations[0]["prj_text"])
                self.assertIn('vhdl work "input1.vhd"', invocations[0]["prj_text"])
                self.assertIn(f"-p {device}", invocations[0]["xst_text"])
                self.assertIn("-top top", invocations[0]["xst_text"])

                # Check ISE 10.1 downstream CLI arguments:
                # Crucially, map omits -ol and -timing for cross-family ISE 10.1 compatibility.
                self.assertEqual(
                    invocations[1]["argv"],
                    ["-dd", "_ngo", "-nt", "timestamp", "-uc", "design.ucf", "-p", device, "design.ngc", "design.ngd"],
                )
                self.assertEqual(
                    invocations[2]["argv"],
                    ["-p", device, "-w", "-o", "design_map.ncd", "design.ngd", "design.pcf"],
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

    def test_refuses_ise14_toolchain_release_banner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "fake_ise14_bin"
            create_fake_ise10_bin(bin_dir)
            proc, out, _ = self._run_cli(root, bin_dir, release="14.7")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Release 14.7", proc.stderr)
            self.assertIn("ISE 10.1 is required", proc.stderr)
            self.assertFalse((out / "design.bit").exists())

    def test_refuses_systemverilog_and_missing_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "fake_ise10_bin"
            create_fake_ise10_bin(bin_dir)
            sv = root / "top.sv"
            sv.write_text(VERILOG_TOP, encoding="ascii")
            proc, out, _ = self._run_cli(root, bin_dir, sources=[sv])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("SystemVerilog", proc.stderr)
            self.assertFalse(out.exists())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "incomplete_bin"
            create_fake_ise10_bin(bin_dir, skip_tool="bitgen")
            proc, out, _ = self._run_cli(root, bin_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("bitgen", proc.stderr)
            self.assertFalse(out.exists())

    def test_existing_output_dir_and_old_bitstream_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "fake_ise10_bin"
            create_fake_ise10_bin(bin_dir)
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
            ("missing_release", "release banner"),
            ("xst_fail", "ISE 10.1 stage 'xst' failed"),
            ("ngdbuild_fail", "ISE 10.1 stage 'ngdbuild' failed"),
            ("map_wrong_part", "MAP target mismatch"),
            ("map_extra_iob", "IOB count"),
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
                bin_dir = root / "fake_ise10_bin"
                create_fake_ise10_bin(bin_dir)
                proc, out, _ = self._run_cli(root, bin_dir, mode=mode)
                self.assertNotEqual(proc.returncode, 0, f"mode {mode} unexpectedly succeeded")
                self.assertIn(expected_err, proc.stderr)
                self.assertFalse(
                    (out / "design.bit").exists(),
                    f"design.bit must NOT be exported when failure mode {mode} triggers",
                )


class Ise10RealToolchainTest(unittest.TestCase):
    """Opt-in real Xilinx ISE 10.1 build tests (skipped unless ISE10_BIN is set)."""

    @unittest.skipUnless(os.environ.get("ISE10_BIN"), "set ISE10_BIN to opt into real Xilinx ISE 10.1 builds")
    def test_real_spartan2_build(self):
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
                    str(ROOT / "scripts" / "build_ise10.py"),
                    "--ise-bin",
                    os.environ["ISE10_BIN"],
                    "--device",
                    "xc2s50-5-tq144",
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
            self.assertIn("Experimental unverified", proc.stdout)


if __name__ == "__main__":
    unittest.main()

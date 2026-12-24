#!/usr/bin/env python3
"""Tests for scripts/open_experimental_spartan.py (vendor-free Spartan-3E & Spartan-6).

Requires Node.js and a toolchain prefix created by scripts/setup_spartan.py:
  python tests/nextpnr/test_open_experimental_spartan.py --toolchain DIR [--work DIR]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "open_experimental_spartan.py"
PARTS_TSV = ROOT / "lib" / "open_spartan.tsv"
SAMPLES = ROOT / "results" / "open-spartan" / "samples"

BAD_V = """\
module top(input clk, output led);
  assign led = ;
endmodule
"""

# (exact_part, base_device, ucf_filename, expected_hdr_prefix, expected_idcode_hex)
ALL_TARGETS: list[tuple[str, str, str, str, str]] = [
    ("XC3S100E-CP132-4", "XC3S100E", "xc3s100e_cp132.ucf", "3s100ecp132", "0x01c10093"),
    ("XC3S250E-CP132-4", "XC3S250E", "xc3s250e_cp132.ucf", "3s250ecp132", "0x01c1a093"),
    ("XC3S500E-FG320-4", "XC3S500E", "xc3s500e_fg320.ucf", "3s500efg320", "0x01c22093"),
    ("XC3S1200E-FG320-4", "XC3S1200E", "xc3s1200e_fg320.ucf", "3s1200efg320", "0x01c2e093"),
    ("XC6SLX9-CSG324-2", "XC6SLX9", "xc6slx9_csg324.ucf", "6slx9csg324", "0x04001093"),
    ("XC6SLX9-CSG324-3", "XC6SLX9", "xc6slx9_csg324.ucf", "6slx9csg324", "0x04001093"),
    ("XC6SLX9-TQG144-2", "XC6SLX9", "xc6slx9_tqg144.ucf", "6slx9tqg144", "0x04001093"),
    ("XC6SLX9-TQG144-3", "XC6SLX9", "xc6slx9_tqg144.ucf", "6slx9tqg144", "0x04001093"),
    ("XC6SLX16-CSG324-2", "XC6SLX16", "xc6slx16_csg324.ucf", "6slx16csg324", "0x04002093"),
    ("XC6SLX16-CSG324-3", "XC6SLX16", "xc6slx16_csg324.ucf", "6slx16csg324", "0x04002093"),
    ("XC6SLX45-CSG324-2", "XC6SLX45", "xc6slx45_csg324.ucf", "6slx45csg324", "0x04008093"),
    ("XC6SLX45-CSG324-3", "XC6SLX45", "xc6slx45_csg324.ucf", "6slx45csg324", "0x04008093"),
]

S6_SPEED_PAIRS: list[tuple[str, str]] = [
    ("XC6SLX9-CSG324-2", "XC6SLX9-CSG324-3"),
    ("XC6SLX9-TQG144-2", "XC6SLX9-TQG144-3"),
    ("XC6SLX16-CSG324-2", "XC6SLX16-CSG324-3"),
    ("XC6SLX45-CSG324-2", "XC6SLX45-CSG324-3"),
]


def default_toolchain() -> Path:
    if platform.system() == "Windows":
        return Path(os.environ["LOCALAPPDATA"]) / "LogicRook" / "silinx"
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "logicrook" / "silinx"


def run_driver(*args: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_parts_tsv() -> None:
    raw = PARTS_TSV.read_text(encoding="utf-8")
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    assert lines[0] == "device\tpart", f"Bad header in {PARTS_TSV}: {lines[0]!r}"
    rows = []
    with PARTS_TSV.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            dev, part = r["device"], r["part"]
            assert dev == dev.upper() and part == part.upper(), f"Non-uppercase row: {r}"
            rows.append((part, dev))
    expected = [(p, d) for p, d, _, _, _ in ALL_TARGETS]
    # The additional packages have a separate full source-to-image sweep.
    with (PARTS_TSV.parent / "open_spartan_pins.tsv").open(encoding="ascii") as stream:
        for entry in csv.DictReader(stream, delimiter="\t"):
            dev, pkg = entry["device"], entry["package"]
            for grade in (["4"] if dev[2:].startswith("3S") else ["2", "3"]):
                expected.append((f"{dev}-{pkg}-{grade}", dev))
    assert len(expected) == 81
    assert rows == expected, f"lib/open_spartan.tsv mismatch:\n  got:      {rows}\n  expected: {expected}"
    print(f"PASS parts_tsv: {len(rows)} exact parts verified")


def test_build_target(
    toolchain: Path,
    work: Path,
    exact_part: str,
    base_device: str,
    ucf_name: str,
    expected_hdr: str,
    expected_idcode: str,
) -> dict[str, object]:
    out = work / exact_part.lower()
    src_top = SAMPLES / "top.v"
    src_core = SAMPLES / "counter_core.v"
    ucf = SAMPLES / ucf_name

    proc = run_driver(
        "--toolchain", str(toolchain),
        "--device", exact_part,
        "--source", str(src_top),
        "--source", str(src_core),
        "--top", "top",
        "--ucf", str(ucf),
        "--out", str(out),
    )
    assert proc.returncode == 0, f"{exact_part} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"

    bit = out / "design.bit"
    assert bit.is_file(), f"{exact_part}: missing design.bit"
    assert bit.stat().st_size > 10000, f"{exact_part}: unexpectedly small design.bit ({bit.stat().st_size})"
    assert not (out / "top.bit").exists(), f"{exact_part}: should export design.bit, not top.bit"
    assert (out / "routed.xdl").is_file() and (out / "routed.xdl").stat().st_size > 0
    assert (out / "timing.txt").is_file() and (out / "timing.txt").stat().st_size > 0

    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert res["device"] == base_device
    assert res["part"] == exact_part
    assert res["exported"] is True
    assert res["bitstream_file"] == "design.bit"
    assert res["timing_met"] is True
    assert res["verified_on_hardware"] is False
    assert res["startup_clk"] == "Cclk"
    assert res["ucf_check"]["port_bits"] == 11
    assert res["ucf_check"]["assigned_pins"] == 11
    assert res["bitstream_header"]["b"].lower().startswith(expected_hdr)
    assert res["idcode"] == expected_idcode, f"{exact_part}: IDCODE {res['idcode']} != {expected_idcode}"
    assert res["cor_register"] is not None, f"{exact_part}: missing cor_register"
    crcs = res["crc_checks"]
    min_crcs = 2 if res["family"] == "spartan6" else 1
    assert len(crcs) >= min_crcs, f"{exact_part}: expected >= {min_crcs} CRC checks, got {len(crcs)}"
    assert all(c["expected"] == c["computed"] for c in crcs), f"{exact_part}: CRC mismatch {crcs}"
    ss = res["seed_search"]
    assert ss["tried_seeds"] == 4 and ss["checked_passing_seeds"] >= 1
    assert res["timing"]["min_period_ns"] > 0 and res["timing"]["max_freq_mhz"] > 0
    print(
        f"PASS {exact_part}: {bit.stat().st_size:,} B, id={res['idcode']}, cor={res['cor_register']}, "
        f"fmax={res['timing']['max_freq_mhz']:.2f} MHz (seed {ss['selected_seed']}/{ss['tried_seeds']}), "
        f"crc={len(crcs)}/{len(crcs)}, sha256={res['bitstream_sha256'][:12]}"
    )
    return res


def test_speed_grade_differentiation(results_by_part: dict[str, dict[str, object]]) -> None:
    for slow_part, fast_part in S6_SPEED_PAIRS:
        p_slow = results_by_part[slow_part]["timing"]["min_period_ns"]
        p_fast = results_by_part[fast_part]["timing"]["min_period_ns"]
        assert p_fast < p_slow, (
            f"Expected {fast_part} ({p_fast} ns) to be strictly faster than {slow_part} ({p_slow} ns)"
        )
        print(f"PASS speed_grade_diff {slow_part} ({p_slow:.3f} ns) vs {fast_part} ({p_fast:.3f} ns)")


def test_startup_clk_and_prom_bin(toolchain: Path, work: Path) -> None:
    src_top = SAMPLES / "top.v"
    src_core = SAMPLES / "counter_core.v"

    checks = [
        ("XC3S250E-CP132-4", "xc3s250e_cp132.ucf", "Cclk", "0x000031e5"),
        ("XC3S250E-CP132-4", "xc3s250e_cp132.ucf", "JtagClk", "0x000131e5"),
        ("XC3S250E-CP132-4", "xc3s250e_cp132.ucf", "UserClk", "0x0000b1e5"),
        ("XC6SLX9-CSG324-3", "xc6slx9_csg324.ucf", "Cclk", "0x3d00"),
        ("XC6SLX9-CSG324-3", "xc6slx9_csg324.ucf", "JtagClk", "0x3d02"),
        ("XC6SLX9-CSG324-3", "xc6slx9_csg324.ucf", "UserClk", "0x3d01"),
    ]
    for part, ucf_name, sclk, expected_cor in checks:
        out = work / f"startup_{part.lower()}_{sclk.lower()}"
        extra = ["--prom-bin"] if sclk == "Cclk" else []
        proc = run_driver(
            "--toolchain", str(toolchain),
            "--device", part,
            "--source", str(src_top),
            "--source", str(src_core),
            "--top", "top",
            "--constraints", str(SAMPLES / ucf_name),  # also verifies --constraints alias
            "--startup-clk", sclk,
            "--seeds", "1",
            "--out", str(out),
            *extra,
        )
        assert proc.returncode == 0, f"startup {part} {sclk} failed: {proc.stdout}\n{proc.stderr}"
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["startup_clk"] == sclk
        assert res["cor_register"] == expected_cor, (
            f"{part} {sclk}: COR {res['cor_register']} != {expected_cor}"
        )
        if sclk == "Cclk":
            pbin = out / "design.bin"
            assert pbin.is_file() and pbin.stat().st_size == int(res["bitstream_header"]["e_len"])
            assert bytes([0xAA, 0x99, 0x55, 0x66]) in pbin.read_bytes()[:64]
        print(f"PASS startup_clk {part} {sclk}: cor={res['cor_register']}")


def test_determinism_and_multiseed_benchmark(
    toolchain: Path,
    work: Path,
) -> list[dict[str, object]]:
    bench_v = SAMPLES / "alu_crc_bench.v"
    # Verify byte-level determinism across repeated multi-seed runs on both families.
    for part, ucf_name in (
        ("XC3S250E-CP132-4", "xc3s250e_cp132.ucf"),
        ("XC6SLX9-CSG324-3", "xc6slx9_csg324.ucf"),
    ):
        d1 = work / f"det_{part.lower()}_a"
        d2 = work / f"det_{part.lower()}_b"
        for out_dir in (d1, d2):
            proc = run_driver(
                "--toolchain", str(toolchain),
                "--device", part,
                "--source", str(SAMPLES / "top.v"),
                "--source", str(SAMPLES / "counter_core.v"),
                "--top", "top",
                "--ucf", str(SAMPLES / ucf_name),
                "--seeds", "2",
                "--out", str(out_dir),
            )
            assert proc.returncode == 0, f"det {part} failed:\n{proc.stdout}\n{proc.stderr}"
        ra = json.loads((d1 / "result.json").read_text(encoding="utf-8"))
        rb = json.loads((d2 / "result.json").read_text(encoding="utf-8"))
        assert ra["bitstream_sha256"] == rb["bitstream_sha256"], f"{part}: non-deterministic design.bit!"
        assert ra["seed_search"]["selected_seed"] == rb["seed_search"]["selected_seed"]
        print(f"PASS determinism {part}: sha256={ra['bitstream_sha256'][:12]}, seed={ra['seed_search']['selected_seed']}")

    bench_targets = [
        ("XC3S250E-CP132-4", "xc3s250e_cp132.ucf"),
        ("XC6SLX9-CSG324-2", "xc6slx9_csg324.ucf"),
        ("XC6SLX9-CSG324-3", "xc6slx9_csg324.ucf"),
    ]
    bench_rows: list[dict[str, object]] = []
    for part, ucf_name in bench_targets:
        # Relax PERIOD to 50 ns so both 1-seed and multi-seed meet timing and export design.bit.
        base_ucf = (SAMPLES / ucf_name).read_text(encoding="utf-8")
        bench_ucf = work / f"bench_{part.lower()}.ucf"
        bench_ucf.write_text(
            base_ucf.replace("PERIOD = 10 ns;", "PERIOD = 50 ns;").replace("PERIOD = 20 ns;", "PERIOD = 50 ns;"),
            encoding="utf-8",
        )
        out_1 = work / f"bench_{part.lower()}_s1"
        out_4 = work / f"bench_{part.lower()}_s4"
        out_h8 = work / f"bench_{part.lower()}_high_s8"

        for out_dir, extra in (
            (out_1, ["--effort", "normal", "--seeds", "1"]),
            (out_4, ["--effort", "normal", "--seeds", "4"]),
            (out_h8, ["--effort", "high", "--seeds", "8"]),
        ):
            proc = run_driver(
                "--toolchain", str(toolchain),
                "--device", part,
                "--source", str(bench_v),
                "--top", "top",
                "--ucf", str(bench_ucf),
                "--out", str(out_dir),
                *extra,
            )
            assert proc.returncode == 0, f"bench {part} {extra} failed:\n{proc.stdout}\n{proc.stderr}"

        r1 = json.loads((out_1 / "result.json").read_text(encoding="utf-8"))
        r4 = json.loads((out_4 / "result.json").read_text(encoding="utf-8"))
        rh8 = json.loads((out_h8 / "result.json").read_text(encoding="utf-8"))

        # Multi-seed monotonic non-regression vs 1-seed baseline (same synthesis effort)
        p1 = r1["timing"]["min_period_ns"]
        p4 = r4["timing"]["min_period_ns"]
        ph8 = rh8["timing"]["min_period_ns"]
        assert p4 <= p1 + 1e-6, f"{part}: 4-seed ({p4} ns) regressed vs 1-seed ({p1} ns)"

        f1 = r1["timing"]["max_freq_mhz"]
        f4 = r4["timing"]["max_freq_mhz"]
        fh8 = rh8["timing"]["max_freq_mhz"]
        gain_4 = round(((f4 - f1) / f1) * 100.0, 2)
        gain_h8 = round(((fh8 - f1) / f1) * 100.0, 2)
        row = {
            "part": part,
            "design": "alu_crc_bench.v",
            "slices_normal": r4["utilization"].get("slices"),
            "luts_normal": r4["utilization"].get("luts"),
            "s1_period_ns": p1,
            "s1_fmax_mhz": f1,
            "s1_pips": r1["utilization"].get("pips"),
            "s4_seed": r4["seed_search"]["selected_seed"],
            "s4_period_ns": p4,
            "s4_fmax_mhz": f4,
            "s4_pips": r4["utilization"].get("pips"),
            "s4_fmax_gain_pct": gain_4,
            "high_s8_seed": rh8["seed_search"]["selected_seed"],
            "high_s8_period_ns": ph8,
            "high_s8_fmax_mhz": fh8,
            "high_s8_pips": rh8["utilization"].get("pips"),
            "high_s8_fmax_gain_pct": gain_h8,
            "sha256_s4": r4["bitstream_sha256"][:16],
        }
        bench_rows.append(row)
        print(
            f"PASS bench {part}: 1-seed={f1:.2f} MHz ({p1:.3f} ns) -> "
            f"4-seed={f4:.2f} MHz (+{gain_4:.2f}%, seed {r4['seed_search']['selected_seed']}) -> "
            f"high+8-seed={fh8:.2f} MHz (+{gain_h8:.2f}%, seed {rh8['seed_search']['selected_seed']})"
        )
    return bench_rows


def test_refusals(toolchain: Path, work: Path) -> None:
    neg = work / "neg"
    neg.mkdir(parents=True, exist_ok=True)
    src_top = SAMPLES / "top.v"
    src_core = SAMPLES / "counter_core.v"
    good_ucf = SAMPLES / "xc3s250e_cp132.ucf"
    good_text = good_ucf.read_text(encoding="utf-8")
    s6_ucf_text = (SAMPLES / "xc6slx9_csg324.ucf").read_text(encoding="utf-8")

    bad_v = neg / "bad.v"
    bad_v.write_text(BAD_V, encoding="utf-8")

    missing_pin_ucf = neg / "missing_pin.ucf"
    missing_pin_ucf.write_text(
        "\n".join(ln for ln in good_text.splitlines() if "led<7>" not in ln) + "\n",
        encoding="utf-8",
    )

    unknown_port_ucf = neg / "unknown_port.ucf"
    unknown_port_ucf.write_text(good_text + 'NET "bogus_sig" LOC = "A3";\n', encoding="utf-8")

    dup_pin_ucf = neg / "dup_pin.ucf"
    dup_pin_ucf.write_text(good_text.replace('LOC = "G1"', 'LOC = "M5"'), encoding="utf-8")

    wrong_pkg_ucf = SAMPLES / "xc3s500e_fg320.ucf"  # B18/G18/J14 are not valid CP132 pads

    no_period_ucf = neg / "no_period.ucf"
    no_period_ucf.write_text(
        "\n".join(ln for ln in good_text.splitlines() if "PERIOD" not in ln) + "\n",
        encoding="utf-8",
    )

    bad_period_net_ucf = neg / "bad_period_net.ucf"
    bad_period_net_ucf.write_text(
        good_text.replace('NET "clk" PERIOD = 20 ns;', 'NET "clk_typo" PERIOD = 20 ns;'),
        encoding="utf-8",
    )

    tight_timing_ucf = neg / "tight_timing.ucf"
    tight_timing_ucf.write_text(
        good_text.replace("PERIOD = 20 ns;", "PERIOD = 0.5 ns;"),
        encoding="utf-8",
    )

    tight_s6_ucf = neg / "tight_s6.ucf"
    tight_s6_ucf.write_text(
        s6_ucf_text.replace("PERIOD = 10 ns;", "PERIOD = 0.5 ns;"),
        encoding="utf-8",
    )

    base_srcs = ["--source", str(src_top), "--source", str(src_core)]
    cases: list[tuple[str, int, list[str]]] = [
        ("wrong_target_bare", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o1"),
        ]),
        ("wrong_target_speed_s3e", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-5",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o2"),
        ]),
        ("wrong_target_speed_s6", 1, [
            "--toolchain", str(toolchain), "--device", "XC6SLX9-TQG144-4",
            *base_srcs, "--top", "top", "--ucf", str(SAMPLES / "xc6slx9_tqg144.ucf"), "--out", str(neg / "o2b"),
        ]),
        ("wrong_target_pkg", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-FG320-4",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o3"),
        ]),
        ("unsupported_part", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S400-PQ208-4",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o4"),
        ]),
        ("missing_pin_ucf", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(missing_pin_ucf), "--out", str(neg / "o5"),
        ]),
        ("unknown_port_ucf", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(unknown_port_ucf), "--out", str(neg / "o6"),
        ]),
        ("duplicate_pin_ucf", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(dup_pin_ucf), "--out", str(neg / "o7"),
        ]),
        ("invalid_pad_for_pkg", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(wrong_pkg_ucf), "--out", str(neg / "o8"),
        ]),
        ("missing_period_ucf", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(no_period_ucf), "--out", str(neg / "o9"),
        ]),
        ("unknown_period_net", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(bad_period_net_ucf), "--out", str(neg / "o10"),
        ]),
        ("timing_not_met_s3e", 3, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4", "--seeds", "1",
            *base_srcs, "--top", "top", "--ucf", str(tight_timing_ucf), "--out", str(neg / "o11"),
        ]),
        ("timing_not_met_s6", 3, [
            "--toolchain", str(toolchain), "--device", "XC6SLX9-CSG324-2", "--seeds", "1",
            *base_srcs, "--top", "top", "--ucf", str(tight_s6_ucf), "--out", str(neg / "o11b"),
        ]),
        ("missing_ucf", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(neg / "nope.ucf"), "--out", str(neg / "o12"),
        ]),
        ("missing_toolchain", 1, [
            "--toolchain", str(neg / "no_tc"), "--device", "XC3S250E-CP132-4",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o13"),
        ]),
        ("bad_verilog", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            "--source", str(bad_v), "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o14"),
        ]),
        ("invalid_startup_clk", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            "--startup-clk", "BogusClk",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o15"),
        ]),
        ("invalid_seed_zero", 1, [
            "--toolchain", str(toolchain), "--device", "XC3S250E-CP132-4",
            "--seed", "0",
            *base_srcs, "--top", "top", "--ucf", str(good_ucf), "--out", str(neg / "o16"),
        ]),
    ]
    for name, expected_rc, cli in cases:
        out_dir = Path(cli[cli.index("--out") + 1])
        proc = run_driver(*cli)
        assert proc.returncode == expected_rc, (
            f"refusal {name}: expected rc={expected_rc}, got {proc.returncode}\n"
            f"STDOUT: {proc.stdout[-500:]}\nSTDERR: {proc.stderr[-500:]}"
        )
        assert not (out_dir / "design.bit").exists(), (
            f"refusal {name}: unexpectedly exported design.bit"
        )
        print(f"PASS refusal {name}: rc={expected_rc}, no design.bit")


def test_removed_limitations(toolchain: Path, work: Path) -> None:
    """Verify removed Spartan-6 & Spartan-3E limitations on real verified bitstreams."""
    lim = work / "limitations"
    lim.mkdir(parents=True, exist_ok=True)
    ucf_s6 = (SAMPLES / "xc6slx9_csg324.ucf").read_text(encoding="utf-8")
    ucf_s3 = (SAMPLES / "xc3s250e_cp132.ucf").read_text(encoding="utf-8")
    ucf_s6_nongclk = (
        ucf_s6.replace('"V10"', '"TEMP_V10"')
        .replace('"M18"', '"V10"')
        .replace('"TEMP_V10"', '"M18"')
    )
    ucf_s6_2clk = ucf_s6.replace(
        'NET "en"  LOC = "F17";',
        'NET "en"  LOC = "F17";\nNET "en" PERIOD = 20 ns;',
    )
    ucf_s6_mux = ucf_s6.replace(
        'NET "rst" LOC = "M18";',
        'NET "rst" LOC = "T8";\nNET "rst" PERIOD = 25 ns;',
    )

    # Positive cases: every case must export a full verified design.bit with 2/2 CRC checks.
    pos_cases: list[tuple[str, str, str, list[str], str]] = [
        (
            "s6_cyinit_lut6",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  reg [7:0] a, b, c, d, e, f, g;
  reg cin;
  wire [7:0] p = a ^ b ^ c ^ d ^ e ^ f;
  wire [7:0] sum = p + g + cin;
  always @(posedge clk) begin
    if (rst) begin a<=1; b<=2; c<=3; d<=4; e<=5; f<=6; g<=7; cin<=0; led<=0; end
    else if (en) begin
      a <= sum; b <= {b[6:0], a[7]}; c <= {c[6:0], b[7]}; d <= {d[6:0], c[7]};
      e <= {e[6:0], d[7]}; f <= {f[6:0], e[7]}; g <= {g[6:0], f[7]};
      cin <= sum[7] ^ a[0];
      led <= sum;
    end
  end
endmodule
""",
        ),
        (
            "s6_cyinit_explicit",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  reg [7:0] a, b, c, d, e, f, g;
  reg cin;
  wire [7:0] s_in = a ^ b ^ c ^ d ^ e ^ f;
  wire [3:0] co0, o0, co1, o1;
  CARRY4 u0 (.CI(1'b0), .CYINIT(cin), .DI(g[3:0]), .S(s_in[3:0]), .CO(co0), .O(o0));
  CARRY4 u1 (.CI(co0[3]), .CYINIT(1'b0), .DI(g[7:4]), .S(s_in[7:4]), .CO(co1), .O(o1));
  always @(posedge clk) begin
    if (rst) begin a<=1; b<=2; c<=3; d<=4; e<=5; f<=6; g<=7; cin<=0; led<=0; end
    else if (en) begin
      a <= {o1, o0}; b <= {b[6:0], a[7]}; c <= {c[6:0], b[7]}; d <= {d[6:0], c[7]};
      e <= {e[6:0], d[7]}; f <= {f[6:0], e[7]}; g <= {g[6:0], f[7]};
      cin <= co1[3] ^ a[0];
      led <= {o1, o0};
    end
  end
endmodule
""",
        ),
        (
            "s6_noncarry_ci",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  reg [7:0] a, b, c, d, e, f, g;
  reg cin;
  wire [7:0] s_in = a ^ b ^ c ^ d ^ e ^ f;
  wire [3:0] co0, o0, co1, o1;
  CARRY4 u0 (.CI(cin), .CYINIT(1'b0), .DI(g[3:0]), .S(s_in[3:0]), .CO(co0), .O(o0));
  CARRY4 u1 (.CI(co0[3]), .CYINIT(1'b0), .DI(g[7:4]), .S(s_in[7:4]), .CO(co1), .O(o1));
  always @(posedge clk) begin
    if (rst) begin a<=1; b<=2; c<=3; d<=4; e<=5; f<=6; g<=7; cin<=0; led<=0; end
    else if (en) begin
      a <= {o1, o0}; b <= {b[6:0], a[7]}; c <= {c[6:0], b[7]}; d <= {d[6:0], c[7]};
      e <= {e[6:0], d[7]}; f <= {f[6:0], e[7]}; g <= {g[6:0], f[7]};
      cin <= co1[3] ^ a[0];
      led <= {o1, o0};
    end
  end
endmodule
""",
        ),
        (
            "s6_nongclk_pin",
            "XC6SLX9-CSG324-3",
            ucf_s6_nongclk,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  always @(posedge clk) if (rst) led <= 0; else if (en) led <= led + 1;
endmodule
""",
        ),
        (
            "s6_two_clocks_nongclk",
            "XC6SLX9-CSG324-3",
            ucf_s6_2clk,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output [7:0] led);
  reg [3:0] c1, c2;
  always @(posedge clk) if (rst) c1 <= 0; else c1 <= c1 + 1;
  always @(posedge en)  if (rst) c2 <= 0; else c2 <= c2 + 1;
  assign led = {c2, c1};
endmodule
""",
        ),
        (
            "s6_fabric_div_clk",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  reg div_clk;
  always @(posedge clk) if (rst) div_clk <= 0; else div_clk <= ~div_clk;
  always @(posedge div_clk) if (rst) led <= 0; else if (en) led <= led + 1;
endmodule
""",
        ),
        (
            "s6_bufh",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire hclk;
  BUFH u_bh (.I(clk), .O(hclk));
  always @(posedge hclk) if (rst) led <= 0; else if (en) led <= led + 1;
endmodule
""",
        ),
        (
            "s3_bufgce",
            "XC3S250E-CP132-4",
            ucf_s3,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire gclk;
  BUFGCE u_buf (.I(clk), .CE(en), .O(gclk));
  always @(posedge gclk) if (rst) led <= 0; else led <= led + 1;
endmodule
""",
        ),
        (
            "s3_bufgce_1",
            "XC3S250E-CP132-4",
            ucf_s3,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire gclk;
  BUFGCE_1 u_buf (.I(clk), .CE(en), .O(gclk));
  always @(posedge gclk) if (rst) led <= 0; else led <= led + 1;
endmodule
""",
        ),
        (
            "s6_bufgce_dyn",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire gclk;
  BUFGCE u_buf (.I(clk), .CE(en), .O(gclk));
  always @(posedge gclk) if (rst) led <= 0; else led <= led + 1;
endmodule
""",
        ),
        (
            "s6_bufgmux_dyn",
            "XC6SLX9-CSG324-3",
            ucf_s6_mux,
            ["--seeds", "1"],
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire gclk;
  BUFGMUX #(.CLK_SEL_TYPE("SYNC")) u_mux (.I0(clk), .I1(rst), .S(en), .O(gclk));
  always @(posedge gclk) led <= led + 1;
endmodule
""",
        ),
    ]

    for name, part, ucf_txt, extra, v_txt in pos_cases:
        v_path = lim / f"{name}.v"
        u_path = lim / f"{name}.ucf"
        out_dir = lim / f"out_{name}"
        v_path.write_text(v_txt, encoding="utf-8")
        u_path.write_text(ucf_txt, encoding="utf-8")
        proc = run_driver(
            "--toolchain", str(toolchain),
            "--device", part,
            "--source", str(v_path),
            "--top", "top",
            "--ucf", str(u_path),
            "--out", str(out_dir),
            *extra,
        )
        assert proc.returncode == 0, f"{name} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
        assert (out_dir / "design.bit").is_file(), f"{name}: missing design.bit"
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["exported"] is True and res["timing_met"] is True
        crcs = res["crc_checks"]
        assert len(crcs) >= 2 and all(c["expected"] == c["computed"] for c in crcs)
        print(
            f"PASS limitation_fix {name}: {part}, {res['bitstream_bytes']:,} B, "
            f"fmax={res['timing']['max_freq_mhz']:.2f} MHz, slices={res['utilization'].get('slices')}, "
            f"crc={len(crcs)}/{len(crcs)}, sha256={res['bitstream_sha256'][:12]}"
        )

    # Verify Spartan-6 --opt-goal area LUT combining reduces slice count vs speed on alu_crc_bench.v.
    bench_v = SAMPLES / "alu_crc_bench.v"
    bench_ucf = lim / "s6_area_bench.ucf"
    bench_ucf.write_text(ucf_s6.replace("PERIOD = 10 ns;", "PERIOD = 50 ns;"), encoding="utf-8")
    out_spd = lim / "out_s6_bench_speed"
    out_area = lim / "out_s6_bench_area"
    for goal, out_dir in (("speed", out_spd), ("area", out_area)):
        proc = run_driver(
            "--toolchain", str(toolchain),
            "--device", "XC6SLX9-CSG324-3",
            "--source", str(bench_v),
            "--top", "top",
            "--ucf", str(bench_ucf),
            "--opt-goal", goal,
            "--seeds", "1",
            "--out", str(out_dir),
        )
        assert proc.returncode == 0, f"s6 bench {goal} failed:\n{proc.stdout}\n{proc.stderr}"
    r_spd = json.loads((out_spd / "result.json").read_text(encoding="utf-8"))
    r_area = json.loads((out_area / "result.json").read_text(encoding="utf-8"))
    sl_spd = r_spd["utilization"]["slices"]
    sl_area = r_area["utilization"]["slices"]
    assert sl_area < sl_spd, f"Expected S6 area combining slices ({sl_area}) < speed slices ({sl_spd})"
    print(f"PASS limitation_fix s6_area_combine: slices {sl_spd} -> {sl_area}, fmax={r_area['timing']['max_freq_mhz']:.2f} MHz")

    # Negative cases: unmeasured Spartan-6 CMTs, unpaired BUFGMUX, and unmet non-GCLK timing stay refused.
    neg_cases: list[tuple[str, str, str, int, str]] = [
        (
            "s6_dcm_sp_refused",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            1,
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire clk0, fb, locked;
  DCM_SP u_dcm (.CLKIN(clk), .CLKFB(fb), .RST(rst), .CLK0(clk0), .LOCKED(locked));
  BUFG u_fb (.I(clk0), .O(fb));
  always @(posedge fb) if (en) led <= led + 1;
endmodule
""",
        ),
        (
            "s6_pll_adv_refused",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            1,
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire clk0, fb_out, fb_in, locked;
  PLL_ADV #(.CLKIN1_PERIOD(10.0), .CLKFBOUT_MULT(4), .CLKOUT0_DIVIDE(4)) u_pll (
    .CLKIN1(clk), .CLKFBIN(fb_in), .RST(rst), .CLKFBOUT(fb_out), .CLKOUT0(clk0), .LOCKED(locked)
  );
  BUFG u_fb (.I(fb_out), .O(fb_in));
  always @(posedge clk0) if (en) led <= led + 1;
endmodule
""",
        ),
        (
            "s6_bufgmux_unpaired_refused",
            "XC6SLX9-CSG324-3",
            ucf_s6,
            1,
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  wire gclk;
  BUFGMUX u_mux (.I0(clk), .I1(1'b0), .S(en), .O(gclk));
  always @(posedge gclk) if (rst) led <= 0; else led <= led + 1;
endmodule
""",
        ),
        (
            "s6_nongclk_timing_fail",
            "XC6SLX9-CSG324-3",
            ucf_s6_nongclk.replace("PERIOD = 10 ns;", "PERIOD = 0.5 ns;"),
            3,
            """\
module top(input clk, input rst, input en, output reg [7:0] led);
  always @(posedge clk) if (rst) led <= 0; else if (en) led <= led + 1;
endmodule
""",
        ),
    ]
    explicit = next(text for name, _, _, _, text in pos_cases if name == "s6_cyinit_explicit")
    neg_cases.append(("s6_dual_carry_refused", "XC6SLX9-CSG324-3", ucf_s6, 1,
                      explicit.replace(".CI(1'b0), .CYINIT(cin)", ".CI(en), .CYINIT(cin)")))
    for name, part, ucf_txt, expected_rc, v_txt in neg_cases:
        v_path = lim / f"{name}.v"
        u_path = lim / f"{name}.ucf"
        out_dir = lim / f"out_{name}"
        v_path.write_text(v_txt, encoding="utf-8")
        u_path.write_text(ucf_txt, encoding="utf-8")
        proc = run_driver(
            "--toolchain", str(toolchain),
            "--device", part,
            "--source", str(v_path),
            "--top", "top",
            "--ucf", str(u_path),
            "--seeds", "1",
            "--out", str(out_dir),
        )
        assert proc.returncode == expected_rc, (
            f"{name}: expected rc={expected_rc}, got {proc.returncode}\n"
            f"STDOUT: {proc.stdout[-400:]}\nSTDERR: {proc.stderr[-400:]}"
        )
        assert not (out_dir / "design.bit").exists(), f"{name}: unexpectedly exported design.bit"
        print(f"PASS limitation_refusal {name}: rc={expected_rc}, no design.bit")


def run_all(
    toolchain: Path,
    work: Path,
    evidence_out: Path | None = None,
    bench_csv_out: Path | None = None,
    focused: bool = False,
) -> None:
    test_parts_tsv()
    if focused:
        test_removed_limitations(toolchain, work)
        return
    results = []
    results_by_part: dict[str, dict[str, object]] = {}
    for exact_part, base_device, ucf_name, hdr, idcode in ALL_TARGETS:
        res = test_build_target(toolchain, work, exact_part, base_device, ucf_name, hdr, idcode)
        results.append(res)
        results_by_part[exact_part] = res
    test_speed_grade_differentiation(results_by_part)
    test_startup_clk_and_prom_bin(toolchain, work)
    bench_rows = test_determinism_and_multiseed_benchmark(toolchain, work)
    test_removed_limitations(toolchain, work)
    test_refusals(toolchain, work)
    if evidence_out is not None:
        evidence_out.parent.mkdir(parents=True, exist_ok=True)
        evidence_out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote evidence summary to {evidence_out}")
    if bench_csv_out is not None and bench_rows:
        bench_csv_out.parent.mkdir(parents=True, exist_ok=True)
        with bench_csv_out.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(bench_rows[0].keys()))
            writer.writeheader()
            writer.writerows(bench_rows)
        print(f"Wrote benchmark CSV to {bench_csv_out}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--toolchain",
        type=Path,
        default=default_toolchain(),
        help=f"Directory created by scripts/setup_spartan.py (default: {default_toolchain()})",
    )
    ap.add_argument("--work", type=Path, default=None, help="Working directory (defaults to temporary dir)")
    ap.add_argument(
        "--write-evidence",
        type=Path,
        default=None,
        help="Optional JSON file path to record build evidence across all targets",
    )
    ap.add_argument(
        "--write-bench-csv",
        type=Path,
        default=None,
        help="Optional CSV file path to record multi-seed optimization benchmark results",
    )
    ap.add_argument(
        "--focused",
        action="store_true",
        help="Run only parts-table and focused removed-limitation positive/negative tests",
    )
    args = ap.parse_args()

    toolchain = args.toolchain.expanduser().resolve()
    if args.work:
        work = args.work.expanduser().resolve()
        work.mkdir(parents=True, exist_ok=True)
        run_all(toolchain, work, args.write_evidence, args.write_bench_csv, focused=args.focused)
    else:
        with tempfile.TemporaryDirectory(prefix="test_open_exp_spartan_") as tmp:
            run_all(toolchain, Path(tmp), args.write_evidence, args.write_bench_csv, focused=args.focused)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

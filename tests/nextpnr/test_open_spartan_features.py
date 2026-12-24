#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Feature and Project-Combine second-opinion tests for the open Spartan route.

Covers:
  1. Independent Project Combine bitstream decoding (0 unexplained, 0 invalid)
     plus negative bit-flip / CRC detection.
  2. Clocking: Spartan-3E DCM_SP, Spartan-6 dynamic BUFGCE/BUFGCE_1/BUFGMUX/BUFGMUX_1,
     and strict refusal of unmeasured Spartan-6 DCM_SP / PLL_ADV.
  3. Block RAM (with bit-for-bit INIT/INITP readback verification from the .bit)
     and multipliers / DSP48A1 (explicit and inferred).
  4. Previously-unbonded package pins on Spartan-3E (FT256 PAD*/IPAD*) and
     Spartan-6 (FGG676 PAD*), plus refusal of outputs on input-only IPAD* sites.
  5. New XC6SLX4 / XA6SLX4 targets: IDCODE 0x04000093, disabled-column check,
     speed-grade differentiation (-2 vs -3), and resource-cap refusal.
  6. Four-sided tri-state and inout routing, decoded simulation and a
     CRC-correct negative test for a missing output enable.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_experimental_spartan import ROOT, default_toolchain, run_driver

sys.path.insert(0, str(ROOT / "scripts"))
import open_experimental_spartan as sp
import open_spartan_decode as dec

DB_DIR = ROOT / "work" / "xilinx"

INIT_00 = "FEDCBA98765432100123456789ABCDEFDEADBEEFCAFEBABE13579BDF2468ACE0"
INIT_01 = "112233445566778899AABBCCDDEEFF0000FFEEDDCCBBAA998877665544332211"
INITP_00 = "A55A5AA5C33C3CC3F00F0FF0123456789ABCDEF00FEDCBA987654321CAFEBABE"

LX4_DISABLED_CLB_X = {2, 5, 8, 10, 11, 12, 15}


def _decode_strict(bit_path: Path) -> dict:
    db_arg = DB_DIR if (DB_DIR / "spartan3.txt").is_file() and (DB_DIR / "spartan6.txt").is_file() else None
    rep = dec.decode_bitstream(bit_path.read_bytes(), db_dir=db_arg, include_routes=True)
    assert rep["crc_ok"], f"{bit_path}: CRC failed in independent decoder"
    assert rep["unexplained_set_bits"] == 0, (
        f"{bit_path}: {rep['unexplained_set_bits']} unexplained bits: {rep['unexplained_sample'][:6]}"
    )
    assert rep["invalid_feature_count"] == 0, (
        f"{bit_path}: {rep['invalid_feature_count']} invalid features: {rep['invalid_features'][:6]}"
    )
    return rep


def _build_and_decode(
    toolchain: Path,
    work: Path,
    name: str,
    device: str,
    verilog: str,
    ucf: str,
    *,
    top: str = "top",
    extra: list[str] | None = None,
) -> tuple[dict, dict, Path]:
    box = work / name
    box.mkdir(parents=True, exist_ok=True)
    v = box / "top.v"
    u = box / "top.ucf"
    out = box / "out"
    v.write_text(verilog, encoding="utf-8")
    u.write_text(ucf, encoding="utf-8")
    proc = run_driver(
        "--toolchain", str(toolchain),
        "--device", device,
        "--source", str(v),
        "--top", top,
        "--ucf", str(u),
        "--seeds", "1",
        "--out", str(out),
        *(extra or []),
    )
    assert proc.returncode == 0, f"{name} ({device}) failed (rc={proc.returncode}):\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}"
    res = json.loads((out / "result.json").read_text(encoding="utf-8"))
    rep = _decode_strict(out / "design.bit")
    print(
        f"PASS {name}: {device} bits={rep['total_set_bits']}/{rep['total_set_bits']} "
        f"unexplained=0 invalid=0 id={rep['idcode']} crc=OK"
    )
    return res, rep, out


def _expect_refused(
    toolchain: Path,
    work: Path,
    name: str,
    device: str,
    verilog: str,
    ucf: str,
    *,
    expected_rc: int = 1,
    message: str | None = None,
) -> None:
    box = work / name
    box.mkdir(parents=True, exist_ok=True)
    v = box / "top.v"
    u = box / "top.ucf"
    out = box / "out"
    v.write_text(verilog, encoding="utf-8")
    u.write_text(ucf, encoding="utf-8")
    proc = run_driver(
        "--toolchain", str(toolchain),
        "--device", device,
        "--source", str(v),
        "--top", "top",
        "--ucf", str(u),
        "--seeds", "1",
        "--out", str(out),
    )
    assert proc.returncode == expected_rc, (
        f"{name}: expected rc={expected_rc}, got {proc.returncode}\n"
        f"STDOUT: {proc.stdout[-500:]}\nSTDERR: {proc.stderr[-500:]}"
    )
    assert not (out / "design.bit").exists(), f"{name}: unexpectedly exported design.bit"
    if message:
        assert message in proc.stderr, proc.stderr
    print(f"PASS refusal {name}: rc={expected_rc}, no design.bit")


def test_clocking(toolchain: Path, work: Path) -> None:
    # 1. Spartan-3E DCM_SP (CLK0 + CLKFX 2x)
    _build_and_decode(
        toolchain,
        work,
        "s3e_dcm_sp",
        "XC3S250E-CP132-4",
        """\
module top(input wire clk, input wire rst, output reg [3:0] q);
  wire clk0, clkfx, fb, gfx, locked;
  DCM_SP #(
    .CLKIN_PERIOD(20.0),
    .CLKFX_MULTIPLY(2),
    .CLKFX_DIVIDE(1),
    .CLK_FEEDBACK("1X")
  ) u_dcm (
    .CLKIN(clk), .CLKFB(fb), .RST(rst),
    .CLK0(clk0), .CLKFX(clkfx), .LOCKED(locked)
  );
  BUFG u_fb (.I(clk0), .O(fb));
  BUFG u_fx (.I(clkfx), .O(gfx));
  always @(posedge gfx) begin
    if (rst) q <= 4'd0;
    else q <= q + {3'b0, locked};
  end
endmodule
""",
        """\
NET "clk" LOC = "B8" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 20 ns;
NET "rst" LOC = "P11" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "M5" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "M11" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "P7" | IOSTANDARD = LVCMOS33;
NET "q<3>" LOC = "P6" | IOSTANDARD = LVCMOS33;
""",
    )

    # 2. Spartan-6 dynamic BUFGCE & BUFGCE_1 (verify +1 INIT_OUT bit)
    s6_ucf_ce = """\
NET "clk" LOC = "V10" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 20 ns;
NET "ce" LOC = "C17" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "P15" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "P16" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "N15" | IOSTANDARD = LVCMOS33;
NET "q<3>" LOC = "N16" | IOSTANDARD = LVCMOS33;
"""
    _, rep_ce, out_ce = _build_and_decode(
        toolchain,
        work,
        "s6_dyn_bufgce",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire ce, output reg [3:0] q);
  wire gclk;
  BUFGCE u_bg (.I(clk), .CE(ce), .O(gclk));
  always @(posedge gclk) q <= q + 4'd1;
endmodule
""",
        s6_ucf_ce,
    )
    _, rep_ce1, _ = _build_and_decode(
        toolchain,
        work,
        "s6_dyn_bufgce_1",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire ce, output reg [3:0] q);
  wire gclk;
  BUFGCE_1 u_bg (.I(clk), .CE(ce), .O(gclk));
  always @(posedge gclk) q <= q + 4'd1;
endmodule
""",
        s6_ucf_ce,
    )
    assert rep_ce1["total_set_bits"] == rep_ce["total_set_bits"] + 1, (
        f"Expected BUFGCE_1 to set +1 INIT_OUT bit vs BUFGCE ({rep_ce1['total_set_bits']} vs {rep_ce['total_set_bits']})"
    )

    # 3. Negative decoder test: flipping 1 bit inside FDRI must fail CRC check
    corrupted = bytearray((out_ce / "design.bit").read_bytes())
    corrupted[len(corrupted) // 2] ^= 0x01
    db_arg = DB_DIR if (DB_DIR / "spartan6.txt").is_file() else None
    rep_bad = dec.decode_bitstream(bytes(corrupted), db_dir=db_arg)
    assert not rep_bad["crc_ok"], "Expected single-bit FDRI flip to fail independent CRC check"
    print("PASS decoder_negative_bitflip: single-bit FDRI corruption caught by CRC")

    # 4. Spartan-6 dynamic BUFGMUX (SYNC & ASYNC) and BUFGMUX_1
    s6_ucf_mux = """\
NET "clk0" LOC = "V10" | IOSTANDARD = LVCMOS33;
NET "clk0" PERIOD = 20 ns;
NET "clk1" LOC = "T8" | IOSTANDARD = LVCMOS33;
NET "clk1" PERIOD = 25 ns;
NET "sel" LOC = "C17" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "P15" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "P16" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "N15" | IOSTANDARD = LVCMOS33;
NET "q<3>" LOC = "N16" | IOSTANDARD = LVCMOS33;
"""
    _, rep_sync, _ = _build_and_decode(
        toolchain,
        work,
        "s6_dyn_bufgmux_sync",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk0, input wire clk1, input wire sel, output reg [3:0] q);
  wire gclk;
  BUFGMUX #(.CLK_SEL_TYPE("SYNC")) u_mux (.I0(clk0), .I1(clk1), .S(sel), .O(gclk));
  always @(posedge gclk) q <= q + 4'd1;
endmodule
""",
        s6_ucf_mux,
    )
    _, rep_async, _ = _build_and_decode(
        toolchain,
        work,
        "s6_dyn_bufgmux_async",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk0, input wire clk1, input wire sel, output reg [3:0] q);
  wire gclk;
  BUFGMUX #(.CLK_SEL_TYPE("ASYNC")) u_mux (.I0(clk0), .I1(clk1), .S(sel), .O(gclk));
  always @(posedge gclk) q <= q + 4'd1;
endmodule
""",
        s6_ucf_mux,
    )
    _, rep_mux1, _ = _build_and_decode(
        toolchain,
        work,
        "s6_dyn_bufgmux_1",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk0, input wire clk1, input wire sel, output reg [3:0] q);
  wire gclk;
  BUFGMUX_1 #(.CLK_SEL_TYPE("SYNC")) u_mux (.I0(clk0), .I1(clk1), .S(sel), .O(gclk));
  always @(posedge gclk) q <= q + 4'd1;
endmodule
""",
        s6_ucf_mux,
    )
    assert rep_async["total_set_bits"] == rep_sync["total_set_bits"] + 1
    assert rep_mux1["total_set_bits"] == rep_sync["total_set_bits"] + 1

    # 5. Spartan-6 DCM_SP and PLL_ADV must stay strictly refused
    _expect_refused(
        toolchain,
        work,
        "s6_dcm_refused",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire ce, output reg [3:0] q);
  wire c0, fb, lk;
  DCM_SP u_dcm (.CLKIN(clk), .CLKFB(fb), .RST(1'b0), .CLK0(c0), .LOCKED(lk));
  BUFG u_fb (.I(c0), .O(fb));
  always @(posedge fb) if (ce) q <= q + 4'd1;
endmodule
""",
        s6_ucf_ce,
    )
    _expect_refused(
        toolchain,
        work,
        "s6_pll_refused",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire ce, output reg [3:0] q);
  wire c0, fbo, fbi, lk;
  PLL_ADV #(.CLKIN1_PERIOD(20.0), .CLKFBOUT_MULT(4), .CLKOUT0_DIVIDE(4)) u_pll (
    .CLKIN1(clk), .CLKFBIN(fbi), .RST(1'b0), .CLKFBOUT(fbo), .CLKOUT0(c0), .LOCKED(lk)
  );
  BUFG u_fb (.I(fbo), .O(fbi));
  always @(posedge c0) if (ce) q <= q + 4'd1;
endmodule
""",
        s6_ucf_ce,
    )


def _assert_bram_init_readback(rep: dict, expected: dict[str, str], label: str) -> None:
    blocks = rep.get("decoded_bram_data") or {}
    assert blocks, f"{label}: decoder found no non-zero BRAM data blocks"
    found: dict[str, str] = {}
    for key, hstr in blocks.items():
        raw_hex = hstr.removeprefix("0x").upper()
        if key.endswith(".DATA"):
            for k in expected:
                m = re.fullmatch(r"INIT_([0-9A-F]{2})", k)
                if not m:
                    continue
                idx = int(m.group(1), 16)
                end = len(raw_hex) - idx * 64
                start = end - 64
                if start >= 0:
                    sl = raw_hex[start:end]
                    if any(ch != "0" for ch in sl):
                        found[k] = sl
        elif key.endswith(".DATAP"):
            for k in expected:
                m = re.fullmatch(r"INITP_([0-9A-F]{2})", k)
                if not m:
                    continue
                idx = int(m.group(1), 16)
                end = len(raw_hex) - idx * 64
                start = end - 64
                if start >= 0:
                    sl = raw_hex[start:end]
                    if any(ch != "0" for ch in sl):
                        found[k] = sl
    for k, exp_hex in expected.items():
        assert found.get(k) == exp_hex.upper(), (
            f"{label}: BRAM {k} readback mismatch: got {found.get(k)!r}, expected {exp_hex.upper()!r}"
        )
    print(f"PASS bram_readback {label}: verified {', '.join(sorted(expected))} bit-for-bit")


def test_bram_and_dsp(toolchain: Path, work: Path) -> None:
    s3e_ucf = """\
NET "clk" LOC = "B8" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 25 ns;
NET "addr<0>" LOC = "P11" | IOSTANDARD = LVCMOS33;
NET "addr<1>" LOC = "L3" | IOSTANDARD = LVCMOS33;
NET "addr<2>" LOC = "K3" | IOSTANDARD = LVCMOS33;
NET "addr<3>" LOC = "B4" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "M5" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "M11" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "P7" | IOSTANDARD = LVCMOS33;
NET "q<3>" LOC = "P6" | IOSTANDARD = LVCMOS33;
"""
    # 1. Spartan-3E RAMB16_S9 with INIT_00, INIT_01, INITP_00 + independent bit-for-bit readback
    _, rep_s3_bram, _ = _build_and_decode(
        toolchain,
        work,
        "s3e_ramb16_init",
        "XC3S250E-CP132-4",
        f"""\
module top(input wire clk, input wire [3:0] addr, output wire [3:0] q);
  wire [7:0] doa;
  wire dopa;
  RAMB16_S9 #(
    .INIT_00(256'h{INIT_00}),
    .INIT_01(256'h{INIT_01}),
    .INITP_00(256'h{INITP_00})
  ) u_ram (
    .CLK(clk), .EN(1'b1), .SSR(1'b0), .WE(1'b0),
    .ADDR({{7'b0, addr}}), .DI(8'h00), .DIP(1'b0),
    .DO(doa), .DOP(dopa)
  );
  assign q = doa[3:0] ^ {{3'b0, dopa}};
endmodule
""",
        s3e_ucf,
    )
    _assert_bram_init_readback(
        rep_s3_bram,
        {"INIT_00": INIT_00, "INIT_01": INIT_01, "INITP_00": INITP_00},
        "s3e_ramb16",
    )

    # 2. Spartan-3E MULT18X18SIO
    _build_and_decode(
        toolchain,
        work,
        "s3e_mult18x18sio",
        "XC3S250E-CP132-4",
        """\
module top(input wire clk, input wire [3:0] addr, output reg [3:0] q);
  wire [35:0] p;
  MULT18X18SIO #(.AREG(1), .BREG(1), .PREG(1)) u_mul (
    .CLK(clk), .CEA(1'b1), .CEB(1'b1), .CEP(1'b1),
    .RSTA(1'b0), .RSTB(1'b0), .RSTP(1'b0),
    .A({14'd0, addr}), .B({14'd0, q}), .BCIN(18'd0), .P(p)
  );
  always @(posedge clk) q <= p[3:0] + 4'd1;
endmodule
""",
        s3e_ucf,
    )

    s6_ucf = """\
NET "clk" LOC = "V10" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 20 ns;
NET "addr<0>" LOC = "C17" | IOSTANDARD = LVCMOS33;
NET "addr<1>" LOC = "C18" | IOSTANDARD = LVCMOS33;
NET "addr<2>" LOC = "D17" | IOSTANDARD = LVCMOS33;
NET "addr<3>" LOC = "D18" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "P15" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "P16" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "N15" | IOSTANDARD = LVCMOS33;
NET "q<3>" LOC = "N16" | IOSTANDARD = LVCMOS33;
"""
    # 3. Spartan-6 RAMB16BWER with INIT_00, INIT_01, INITP_00 + independent bit-for-bit readback
    _, rep_s6_bram, _ = _build_and_decode(
        toolchain,
        work,
        "s6_ramb16bwer_init",
        "XC6SLX9-CSG324-3",
        f"""\
module top(input wire clk, input wire [3:0] addr, output wire [3:0] q);
  wire [31:0] doa;
  wire [3:0] dopa;
  RAMB16BWER #(
    .DATA_WIDTH_A(9),
    .DATA_WIDTH_B(9),
    .INIT_00(256'h{INIT_00}),
    .INIT_01(256'h{INIT_01}),
    .INITP_00(256'h{INITP_00})
  ) u_ram (
    .CLKA(clk), .ENA(1'b1), .RSTA(1'b0), .REGCEA(1'b1), .WEA(4'b0),
    .ADDRA({{7'b0, addr, 3'b0}}), .DIA(32'd0), .DIPA(4'd0),
    .DOA(doa), .DOPA(dopa),
    .CLKB(clk), .ENB(1'b0), .RSTB(1'b0), .REGCEB(1'b0), .WEB(4'b0),
    .ADDRB(14'd0), .DIB(32'd0), .DIPB(4'd0)
  );
  assign q = doa[3:0] ^ dopa;
endmodule
""",
        s6_ucf,
    )
    _assert_bram_init_readback(
        rep_s6_bram,
        {"INIT_00": INIT_00, "INIT_01": INIT_01, "INITP_00": INITP_00},
        "s6_ramb16bwer",
    )

    # 4. Spartan-6 RAMB8BWER with INIT_00
    _build_and_decode(
        toolchain,
        work,
        "s6_ramb8bwer_init",
        "XC6SLX9-CSG324-3",
        f"""\
module top(input wire clk, input wire [3:0] addr, output wire [3:0] q);
  wire [15:0] doa;
  wire [1:0] dopa;
  RAMB8BWER #(
    .DATA_WIDTH_A(9),
    .DATA_WIDTH_B(9),
    .RAM_MODE("TDP"),
    .INIT_00(256'h{INIT_00})
  ) u_ram8 (
    .CLKAWRCLK(clk), .ENAWREN(1'b1), .RSTA(1'b0), .REGCEA(1'b1), .WEAWEL(2'b0),
    .ADDRAWRADDR({{6'b0, addr, 3'b0}}), .DIADI(16'd0), .DIPADIP(2'd0),
    .DOADO(doa), .DOPADOP(dopa),
    .CLKBRDCLK(clk), .ENBRDEN(1'b0), .RSTBRST(1'b0), .REGCEBREGCE(1'b0), .WEBWEU(2'b0),
    .ADDRBRDADDR(13'd0), .DIBDI(16'd0), .DIPBDIP(2'd0)
  );
  assign q = doa[3:0] ^ {{2'b0, dopa}};
endmodule
""",
        s6_ucf,
    )

    # 5. Spartan-6 explicit DSP48A1 with CARRYIN(1'b0) (regression test for TIEOFF fix)
    _build_and_decode(
        toolchain,
        work,
        "s6_dsp48a1_explicit",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire [3:0] addr, output reg [3:0] q);
  wire [47:0] p;
  DSP48A1 #(.A0REG(0), .A1REG(1), .B0REG(0), .B1REG(1), .PREG(1)) u_dsp (
    .CLK(clk), .A({14'd0, addr}), .B({14'd0, q}), .C(48'd0), .D(18'd0),
    .OPMODE(8'b00000001), .CARRYIN(1'b0),
    .CEA(1'b1), .CEB(1'b1), .CEC(1'b0), .CED(1'b0), .CEM(1'b1), .CEP(1'b1),
    .CECARRYIN(1'b0), .CEOPMODE(1'b0),
    .RSTA(1'b0), .RSTB(1'b0), .RSTC(1'b0), .RSTD(1'b0), .RSTM(1'b0), .RSTP(1'b0),
    .RSTCARRYIN(1'b0), .RSTOPMODE(1'b0), .P(p)
  );
  always @(posedge clk) q <= p[3:0] + 4'd1;
endmodule
""",
        s6_ucf,
    )

    # 6. Spartan-6 inferred multiplier (a * b)
    _build_and_decode(
        toolchain,
        work,
        "s6_dsp48a1_inferred",
        "XC6SLX9-CSG324-3",
        """\
module top(input wire clk, input wire [3:0] addr, output reg [3:0] q);
  reg [7:0] ra, rb;
  reg [15:0] prod;
  always @(posedge clk) begin
    ra <= {ra[3:0], addr};
    rb <= {rb[3:0], q};
    prod <= ra * rb;
    q <= prod[15:12] ^ prod[3:0];
  end
endmodule
""",
        s6_ucf,
    )


def test_unbonded_pins_and_lx4(toolchain: Path, work: Path) -> None:
    # 1. Previously-unbonded Spartan-3E FT256 pins (IPAD* input + PAD* outputs)
    _, _, ft256 = sp.package_mapping("XC3S250E", "FT256")
    unb_pad = [k for k, v in sorted(ft256.items()) if v["router_pin"].startswith("PAD")]
    unb_ipad = [k for k, v in sorted(ft256.items()) if v["router_pin"].startswith("IPAD")]
    gclk_ft = [k for k, v in ft256.items() if v["router_pin"] == "B8"][0]
    _build_and_decode(
        toolchain,
        work,
        "s3e_unbonded_ft256",
        "XC3S250E-FT256-4",
        """\
module top(input wire clk, input wire din, output reg [2:0] q);
  always @(posedge clk) q <= q + {2'b0, din};
endmodule
""",
        f"""\
NET "clk" LOC = "{gclk_ft}" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 25 ns;
NET "din" LOC = "{unb_ipad[0]}" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "{unb_pad[0]}" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "{unb_pad[1]}" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "{unb_pad[2]}" | IOSTANDARD = LVCMOS33;
""",
    )

    # Output assigned to input-only unbonded IPAD* must be refused
    _expect_refused(
        toolchain,
        work,
        "s3e_unbonded_ipad_out_refused",
        "XC3S250E-FT256-4",
        """\
module top(input wire clk, input wire din, output reg q);
  always @(posedge clk) q <= din;
endmodule
""",
        f"""\
NET "clk" LOC = "{gclk_ft}" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 25 ns;
NET "din" LOC = "{unb_pad[0]}" | IOSTANDARD = LVCMOS33;
NET "q" LOC = "{unb_ipad[0]}" | IOSTANDARD = LVCMOS33;
""",
    )

    # 2. Previously-unbonded Spartan-6 FGG676 pins (PAD* input + outputs)
    _, _, fgg = sp.package_mapping("XC6SLX45", "FGG676")
    unb_fgg = [k for k, v in sorted(fgg.items()) if v["router_pin"].startswith("PAD")]
    gclk_fgg = [k for k, v in fgg.items() if v["router_pin"] == "L15"][0]
    _build_and_decode(
        toolchain,
        work,
        "s6_unbonded_fgg676",
        "XC6SLX45-FGG676-3",
        """\
module top(input wire clk, input wire din, output reg [2:0] q);
  always @(posedge clk) q <= q + {2'b0, din};
endmodule
""",
        f"""\
NET "clk" LOC = "{gclk_fgg}" | IOSTANDARD = LVCMOS33;
NET "clk" PERIOD = 20 ns;
NET "din" LOC = "{unb_fgg[0]}" | IOSTANDARD = LVCMOS33;
NET "q<0>" LOC = "{unb_fgg[1]}" | IOSTANDARD = LVCMOS33;
NET "q<1>" LOC = "{unb_fgg[2]}" | IOSTANDARD = LVCMOS33;
NET "q<2>" LOC = "{unb_fgg[3]}" | IOSTANDARD = LVCMOS33;
""",
    )

    # 3. XC6SLX4-CPG196 (-2 vs -3 speed diff, IDCODE 0x04000093, 0 disabled sites in XDL)
    _, _, lx4 = sp.package_mapping("XC6SLX4", "CPG196")
    gclk_lx4 = [k for k, v in lx4.items() if v["router_pin"] == "V10"][0]
    ios_lx4 = [k for k in sorted(lx4) if k != gclk_lx4][:8]
    lx4_v = """\
module top(input wire clk, input wire [3:0] a, output reg [3:0] q);
  reg [15:0] cnt;
  wire [47:0] p;
  DSP48A1 #(.A0REG(0), .A1REG(1), .B0REG(0), .B1REG(1), .PREG(1)) u_dsp (
    .CLK(clk), .A({14'd0, a}), .B({14'd0, cnt[3:0]}), .C(48'd0), .D(18'd0),
    .OPMODE(8'b00000001), .CARRYIN(1'b0),
    .CEA(1'b1), .CEB(1'b1), .CEC(1'b0), .CED(1'b0), .CEM(1'b1), .CEP(1'b1),
    .CECARRYIN(1'b0), .CEOPMODE(1'b0),
    .RSTA(1'b0), .RSTB(1'b0), .RSTC(1'b0), .RSTD(1'b0), .RSTM(1'b0), .RSTP(1'b0),
    .RSTCARRYIN(1'b0), .RSTOPMODE(1'b0), .P(p)
  );
  always @(posedge clk) begin
    cnt <= cnt + 16'd1;
    q <= cnt[15:12] ^ p[3:0];
  end
endmodule
"""
    lx4_ucf = (
        f'NET "clk" LOC = "{gclk_lx4}" | IOSTANDARD = LVCMOS33;\n'
        f'NET "clk" PERIOD = 20 ns;\n'
        + "".join(f'NET "a<{i}>" LOC = "{ios_lx4[i]}" | IOSTANDARD = LVCMOS33;\n' for i in range(4))
        + "".join(f'NET "q<{i}>" LOC = "{ios_lx4[4 + i]}" | IOSTANDARD = LVCMOS33;\n' for i in range(4))
    )
    res2, rep2, out2 = _build_and_decode(toolchain, work, "xc6slx4_g2", "XC6SLX4-CPG196-2", lx4_v, lx4_ucf)
    res3, rep3, out3 = _build_and_decode(toolchain, work, "xc6slx4_g3", "XC6SLX4-CPG196-3", lx4_v, lx4_ucf)
    assert res2["idcode"] == "0x04000093" and res3["idcode"] == "0x04000093"
    assert rep2["device"] == "XC6SLX4" and rep3["device"] == "XC6SLX4"
    assert res3["timing"]["min_period_ns"] < res2["timing"]["min_period_ns"], (
        f"Expected XC6SLX4 -3 ({res3['timing']['min_period_ns']}) < -2 ({res2['timing']['min_period_ns']})"
    )
    # Verify zero placed tiles in disabled XC6SLX4 columns/regions
    for out_d in (out2, out3):
        xdl = (out_d / "routed.xdl").read_text(encoding="utf-8")
        for tname in re.findall(r"placed\s+([A-Z0-9_]+_X\d+Y\d+)\s+", xdl):
            m = re.match(r"^([A-Z0-9_]+)_X(\d+)Y(\d+)$", tname)
            if not m:
                continue
            pref, x, y = m.group(1), int(m.group(2)), int(m.group(3))
            reg = y // 16
            if pref in ("CLEXL", "CLEXM"):
                assert x not in LX4_DISABLED_CLB_X, f"XC6SLX4 placed slice in disabled tile {tname}"
            elif pref == "BRAMSITE2":
                assert not (x == 13 or (x == 3 and reg == 0)), f"XC6SLX4 placed BRAM in disabled tile {tname}"
            elif pref == "MACCSITE2":
                assert not (x == 6 and reg in (0, 3)), f"XC6SLX4 placed DSP in disabled tile {tname}"
    print(
        f"PASS xc6slx4_checks: -2={res2['timing']['min_period_ns']:.3f} ns, "
        f"-3={res3['timing']['min_period_ns']:.3f} ns, 0 disabled sites"
    )

    # 4. XC6SLX4 resource-cap refusal (9 DSP48A1 > capacity 8)
    dsps_v = "\n".join(
        f"""  wire [47:0] p{i};
  DSP48A1 #(.A0REG(0), .A1REG(1), .B0REG(0), .B1REG(1), .PREG(1)) u_d{i} (
    .CLK(clk), .A({{14'd0, a}}), .B({{14'd0, q}}), .C(48'd0), .D(18'd0),
    .OPMODE(8'b00000001), .CARRYIN(1'b0),
    .CEA(1'b1), .CEB(1'b1), .CEC(1'b0), .CED(1'b0), .CEM(1'b1), .CEP(1'b1),
    .CECARRYIN(1'b0), .CEOPMODE(1'b0),
    .RSTA(1'b0), .RSTB(1'b0), .RSTC(1'b0), .RSTD(1'b0), .RSTM(1'b0), .RSTP(1'b0),
    .RSTCARRYIN(1'b0), .RSTOPMODE(1'b0), .P(p{i})
  );"""
        for i in range(9)
    )
    xor_expr = " ^ ".join(f"p{i}[3:0]" for i in range(9))
    _expect_refused(
        toolchain,
        work,
        "xc6slx4_over_dsp_refused",
        "XC6SLX4-CPG196-3",
        f"module top(input wire clk, input wire [3:0] a, output reg [3:0] q);\n{dsps_v}\n  always @(posedge clk) q <= {xor_expr};\nendmodule\n",
        lx4_ucf,
    )


TRI_PARTS = {
    "9": "XC6SLX9-TQG144-2",
    "16": "XC6SLX16-FTG256-2",
    "45": "XC6SLX45-CSG324-2",
    "3": "XC3S250E-CP132-4",
}


def _simulate_tristate(rep: dict, pins: dict, package: str) -> list[str]:
    """Replay the sample from Project Combine routes and LUT contents alone."""
    routes = dec.S6Routes(rep, package, DB_DIR)
    pads = {name: routes.pad(pin) for name, pin in pins.items() if name != "clk"}
    for side in "nesw":
        y, p, r = (pads[prefix + side] for prefix in "ypr")
        assert "disable" in y and "disable" in p, f"missing enable on {side}"
        assert y["disable"] == p["disable"] and y["data"] == p["data"]
        assert "inputs" not in y and "disable" not in r
        assert r["data"] in p["inputs"], f"wrong input route on {side}"
    # One FF with its direct AX input, an XOR and an inverter in the same slice.
    # Check the complete truth tables, including unused input combinations.
    luts = routes.luts
    assert len(luts) == 2
    tile, bel, _ = next(iter(luts)).split(".")
    cls, xy = tile.split("_X")
    x, y = map(int, xy.split("Y"))
    assert routes.features[tile, bel, "MUX_FFA"] == "AX"

    def src(pin):
        return routes.source(x, y, routes.wires[cls, f"{bel}.{pin}"])

    assert src("AX") in pads["a"]["inputs"]
    xor = int(luts[f"{tile}.{bel}.A6LUT"], 16)
    inv = int(luts[f"{tile}.{bel}.B6LUT"], 16)
    assert xor == 0x6666666666666666 and inv == 0x5555555555555555
    vectors = []
    for v in range(16):
        q, a, b, ext = ((v >> j) & 1 for j in (3, 2, 1, 0))
        values = {src("AQ"): q}
        for name, value in (("a", a), ("b", b)):
            for node in pads[name]["inputs"]:
                values[node] = value
        values[src("A")] = (xor >> (values[src("A1")] + 2 * values[src("A2")])) & 1
        values[src("B")] = (inv >> values[src("B1")]) & 1
        outputs, inputs = "", ""
        for side, disabled in zip("nesw", (q, b, 1 - b, q ^ b)):
            ypad, ppad = pads["y" + side], pads["p" + side]
            output = "z" if values[ypad["disable"]] else str(values[ypad["data"]])
            assert output == ("z" if disabled else str(a)), (v, side, output)
            outputs += output
            for node in ppad["inputs"]:
                values[node] = ext if values[ppad["disable"]] else values[ppad["data"]]
            sample = values[pads["r" + side]["data"]]
            assert sample == (ext if disabled else a)
            inputs += str(sample)
        vectors.append(outputs + inputs)
    return vectors


def _remove_enable(raw: bytes, rep: dict) -> bytes:
    # LX9 sample has a single type-2 FDRI write. Remove a MUX_T bit and
    # repair both CRCs so the semantic check must detect the missing path.
    feat = next(f for f in rep["features"] if f["name"] == "MUX_T" and f["value"] == "T1")
    [(region, frame, bit)] = feat["positions"]
    assert region == "main"
    start = raw.index(bytes.fromhex("5060"), raw.index(bytes.fromhex("aa995566"))) + 6
    offset = start + frame * 130 + (1039 - bit) // 8
    data = bytearray(raw)
    mask = 1 << (bit % 8)
    assert data[offset] & mask
    data[offset] ^= mask
    for old, new in dec.parse_bitstream(bytes(data)).crc_checks:
        loc = raw.rindex(old.to_bytes(4, "big"))
        data[loc:loc + 4] = new.to_bytes(4, "big")
    return bytes(data)


def _rtl_vectors(samples: Path, work: Path) -> list[str] | None:
    def binary(name):
        return shutil.which(name) or shutil.which(name, path=str(ROOT.parent.parent / "toolchain" / "bin"))

    iverilog, vvp = binary("iverilog"), binary("vvp")
    if not iverilog or not vvp:
        print("SKIP Icarus comparison (iverilog/vvp unavailable), checking truth tables")
        return None
    sim = work / "tristate.vvp"
    subprocess.run([iverilog, "-s", "tb", "-o", sim, samples / "tristate.v",
                    samples / "tristate_tb.v"], check=True)
    return subprocess.check_output([vvp, sim], text=True).splitlines()


def test_tristate(toolchain: Path, work: Path, rotate: bool = False) -> None:
    samples = ROOT / "results" / "open-spartan" / "samples"
    rtl = (samples / "tristate.v").read_text()
    expected = _rtl_vectors(samples, work)
    for tag, part in TRI_PARTS.items():
        ucf = (samples / f"tristate_{tag}.ucf").read_text()
        pins = dict(re.findall(r'NET "(\w+)" LOC = "(\w+)"', ucf))
        _, rep, out = _build_and_decode(toolchain, work, f"tri_{tag}", part, rtl, ucf)
        if tag == "3":
            xdl = (out / "routed.xdl").read_text()
            assert len(re.findall(r'inpin "[py][nesw]" T1 ', xdl)) == 8
            assert xdl.count("T1INV::T1") == 8
            # Ordinary outputs also select T1, but invert it. Check the
            # eight switched sites individually using CP132's BOND36.
            db = dec.load_prjcombine_text("spartan3", DB_DIR)
            bond = db.split("bond BOND36 {", 1)[1].split("}", 1)[0]
            sites = {pin: (side, int(pos), idx) for pin, side, pos, idx in
                     re.findall(r"pin (\w+) = IOB_([NESW])(\d+)_(\d+);", bond)}
            width, height = rep["grid"]
            for name, pin in pins.items():
                if name[0] not in "yp":
                    continue
                side, pos, idx = sites[pin]
                assert side.lower() == name[1]
                x, y = {"W": (0, pos), "E": (width - 1, pos),
                        "S": (pos, 0), "N": (pos, height - 1)}[side]
                attrs = {f["name"]: f["value"] for f in rep["features"]
                         if f["tile"] == f"IOI_X{x}Y{y}" and f["owner"] == f"IOI[{idx}]"}
                assert attrs["MUX_T"] == "T1" and attrs["MUX_O"] == "O1"
                assert not any(k.startswith("T1 = ^") for k in attrs)
            continue
        package = part.split("-")[1]
        vectors = _simulate_tristate(rep, pins, package)
        if expected is not None:
            assert vectors == expected, (part, vectors, expected)
            print(f"PASS {part}: all 16 decoded vectors match Icarus")
        (out / "vectors.txt").write_text("\n".join(vectors) + "\n")
        if tag == "9":
            bad = _remove_enable((out / "design.bit").read_bytes(), rep)
            mutated = dec.decode_bitstream(bad, db_dir=DB_DIR, include_routes=True)
            assert mutated["crc_ok"]
            try:
                _simulate_tristate(mutated, pins, package)
            except AssertionError as exc:
                assert "missing enable" in str(exc)
            else:
                raise AssertionError("accepted a missing MUX_T")
            print("PASS missing MUX_T refused with valid CRCs")
            if rotate:
                for shift in (1, 2, 3):
                    def turn(m):
                        side = "nesw"[("nesw".index(m[2]) + shift) % 4]
                        return f'"{m[1]}{side}"'

                    moved = re.sub(r'"([ypr])([nesw])"', turn, ucf)
                    moved_pins = dict(re.findall(r'NET "(\w+)" LOC = "(\w+)"', moved))
                    _, image, _ = _build_and_decode(toolchain, work, f"rotate{shift}", part, rtl, moved)
                    assert _simulate_tristate(image, moved_pins, package) == vectors
    _expect_refused(toolchain, work, "tri_off", TRI_PARTS["9"],
                    "module top(output y); assign y = 1'bz; endmodule\n",
                    'NET "y" LOC = "P115" | IOSTANDARD = LVCMOS33;\n',
                    message="Pin 'y' (P115): permanently disabled")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--toolchain", type=Path, default=default_toolchain())
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--tristate-only", action="store_true")
    ap.add_argument("--rotate", action="store_true", help="Try each enable source on every LX9 side")
    args = ap.parse_args()
    toolchain = args.toolchain.expanduser().resolve()

    def run(work):
        if not args.tristate_only:
            test_clocking(toolchain, work)
            test_bram_and_dsp(toolchain, work)
            test_unbonded_pins_and_lx4(toolchain, work)
        test_tristate(toolchain, work, args.rotate)

    if args.work:
        work = args.work.expanduser().resolve()
        work.mkdir(parents=True, exist_ok=True)
        run(work)
    else:
        with tempfile.TemporaryDirectory(prefix="test_open_spartan_features_") as tmp:
            run(Path(tmp))
    print("TRISTATE TESTS PASSED" if args.tristate_only else "ALL FEATURE AND PROJECT-COMBINE TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

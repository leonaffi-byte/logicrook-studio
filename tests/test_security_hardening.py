# SPDX-License-Identifier: MPL-2.0
"""Security, parser, OOM, and MAX V hardening regression suite."""
from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import open_experimental_spartan as exp_spartan
import open_maxv_image as maxv_image
import open_pld
import open_tristate
import openfpga_verify


def _load_fpgaflow_cli():
    loader = importlib.machinery.SourceFileLoader("fpgaflow_cli_sec", str(ROOT / "bin/fpgaflow"))
    spec = importlib.util.spec_from_loader("fpgaflow_cli_sec", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


FPGAFLOW = _load_fpgaflow_cli()


# ---------------------------------------------------------------------------
# 1. P0-1 (V-CRIT-02): bin/fpgaflow (the scripts: test_flow_scripts.py)
# ---------------------------------------------------------------------------


class TestDesignCfgAndCliHardening:
    @pytest.mark.parametrize(
        "payload",
        [
            'TOP=$(touch {canary})\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP=`touch {canary}`\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP=top; touch {canary}\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP="top|id"\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP=$HOME\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nCLK="$(touch {canary})"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nFLOW_CLOCKS="$(touch {canary})=50"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\ntouch {canary}\n',
            'export EVIL=1\nTOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v; exec"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="-f a.v"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="exec -- touch {canary};"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE=" exec -- id"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="abc -exe /bin/sh"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="abc9 -exe /bin/sh"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="tee -o /tmp/pwn stat"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="log -f /tmp/pwn"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="write_file /tmp/pwn"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nYOSYS_PRE="!id"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nSYNTH_EXTRA="-abc9; exec -- id"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nSYNTH_EXTRA="-abc9 -edif notes.txt"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nPNR_OPTS="--foo; id"\n',
            'TOP=top\nDEVICE=hx1k\nPACKAGE=tq144\nSRCS="a.v"\nPNR_OPTS="--write /tmp/x"\n',
        ],
    )
    def test_malicious_design_cfg_rejected_without_execution(self, tmp_path: Path, payload: str):
        canary = tmp_path / "pwned"
        cfg_text = payload.format(canary=canary.as_posix())
        with pytest.raises(ValueError):
            FPGAFLOW.parse_cfg_text(cfg_text, "design.cfg")
        assert not canary.exists()

        design_dir = tmp_path / "proj"
        design_dir.mkdir()
        (design_dir / "a.v").write_text("module top; endmodule\n", encoding="utf-8")
        (design_dir / "design.cfg").write_text(cfg_text, encoding="utf-8")
        with pytest.raises(SystemExit) as exc:
            FPGAFLOW.read_cfg(str(design_dir))
        assert exc.value.code == FPGAFLOW.REFUSED
        assert not canary.exists()

    def test_valid_design_cfg_parses(self, tmp_path: Path, monkeypatch, capsys):
        monkeypatch.setenv("PNR_OPTS", "--mine")
        (tmp_path / "design.cfg").write_text(
            '# comment line\n'
            'TOP=acc8\n'
            'SRCS="a.v ../common/b.v /lib/größe@2.v"\n'
            'CLK=clk_12mhz\n'
            'DEVICE=hx1k\n'
            'PACKAGE=tq144\n'
            'FREQ=50.5\t# MHz (target; note)\n'
            'PNR_OPTS="${PNR_OPTS:-} --pcf-allow-unconstrained"\n'
            'LD_PRELOAD="/tmp/evil.so"\n'
            'FLOW_CLOCKS="clk_12mhz=12 clk_fast=50"\n'
            'YOSYS_PRE="read_verilog -lib ../../tests/hardip/cells_extra.v;"\t# cells\n'
            'CHECK_RST=40\t# cycles\n',
            encoding="utf-8",
        )
        cfg = FPGAFLOW.read_cfg(str(tmp_path))
        assert cfg["TOP"] == "acc8"
        assert cfg["SRCS"] == "a.v ../common/b.v /lib/größe@2.v"
        assert cfg["CLK"] == "clk_12mhz"
        assert cfg["FREQ"] == "50.5"
        assert cfg["PNR_OPTS"] == "--mine --pcf-allow-unconstrained"
        assert "LD_PRELOAD" not in cfg and "ignored: LD_PRELOAD" in capsys.readouterr().err

    def test_board_key_in_design_cfg_accepted_and_shell_payload_not_executed(self, tmp_path: Path):
        canary = tmp_path / "board_pwned"
        (tmp_path / "a.v").write_text("module top; endmodule\n", encoding="utf-8")
        (tmp_path / "design.cfg").write_text(
            'TOP=top\nDEVICE=LFE5U-85F\nPACKAGE=CABGA381\nSRCS="a.v"\nBOARD=ulx3s\n',
            encoding="utf-8",
        )
        cfg = FPGAFLOW.read_cfg(str(tmp_path))
        assert cfg["TOP"] == "top"
        assert cfg["DEVICE"] == "LFE5U-85F"

        (tmp_path / "design.cfg").write_text(
            f'TOP=top\nDEVICE=LFE5U-85F\nPACKAGE=CABGA381\nSRCS="a.v"\nBOARD=$(touch {canary.as_posix()})\n',
            encoding="utf-8",
        )
        FPGAFLOW.read_cfg(str(tmp_path))
        assert not canary.exists()

    def test_validate_ident_and_read_ports_block_yosys_exec_injection(self, tmp_path: Path):
        for good in ("top", "_clk0", "mod$1", "Acc_Top_2"):
            assert FPGAFLOW.validate_ident(good) == good
        for bad in ("", "1bad", "a; exec -- id", 'a"b', "$(id)", "`id`", "top name", "a|b"):
            with pytest.raises(ValueError):
                FPGAFLOW.validate_ident(bad)

        (tmp_path / "a.v").write_text("module top(input clk); endmodule\n", encoding="utf-8")
        with patch.object(FPGAFLOW.subprocess, "run") as mock_run:
            with pytest.raises(SystemExit) as exc:
                FPGAFLOW.read_ports("ice40", str(tmp_path), ["a.v"], "a; exec -- id", str(tmp_path / "w"))
            assert exc.value.code == FPGAFLOW.REFUSED
            mock_run.assert_not_called()

            with pytest.raises(SystemExit) as exc:
                FPGAFLOW.read_ports("ice40", str(tmp_path), ['a.v"; exec -- id'], "top", str(tmp_path / "w"))
            assert exc.value.code == FPGAFLOW.REFUSED
            mock_run.assert_not_called()


# ---------------------------------------------------------------------------
# 3. V-SEC-06: scripts/open_experimental_spartan.py
# ---------------------------------------------------------------------------


class TestExperimentalSpartanSources:
    @staticmethod
    def run(tmp_path: Path, source: Path) -> int:
        """The driver up to its tri-state step, without the FPGA tools."""
        ucf = tmp_path / "top.ucf"
        ucf.write_text("", encoding="utf-8")
        node = subprocess.CompletedProcess([], 0, stdout="v22.0.0")
        with patch.object(exp_spartan, "check_toolchain", return_value={}), \
                patch.object(exp_spartan, "node_flags", return_value=[]), \
                patch.object(exp_spartan.subprocess, "run", return_value=node):
            return exp_spartan.main([
                "--device", "XC6SLX9-TQG144-2", "--top", "top", "--source", str(source), "--ucf", str(ucf),
                "--toolchain", str(tmp_path), "--out", str(tmp_path / "out"), "--node", sys.executable, "--yosys", "wasm",
            ])

    def test_a_quote_in_a_path_never_reaches_yosys(self, tmp_path: Path, capsys):
        source = tmp_path / 'x"; !id; log "z.v'
        try:
            source.write_text("module top(output y); assign y = 1'bz; endmodule\n", encoding="utf-8")
        except OSError:
            pytest.skip("Windows does not allow a quote in a file name")
        assert self.run(tmp_path, source) == 1
        assert "Rename" in capsys.readouterr().err

    def test_a_refused_source_gives_a_message(self, tmp_path: Path, capsys):
        source = tmp_path / "top.v"
        source.write_text("module top(input a, e, output y); notif0 (y, a, e); endmodule\n", encoding="utf-8")
        assert self.run(tmp_path, source) == 1
        assert "ERROR: Yosys turns the enable of notif0 around" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 4. V-SEC-05: scripts/open_tristate.py
# ---------------------------------------------------------------------------


class TestOpenTristateSources:
    @pytest.mark.parametrize("name", ["beside.vh", "../inc/defs.vh", "{root}/inc/defs.vh", "linked.vh"])
    @pytest.mark.parametrize("level, floating", [("1'bz", True), ("1'b1", False)])
    def test_an_include_counts_wherever_it_is(self, tmp_path: Path, name: str, level: str, floating: bool):
        """Without a z in it the answer is False only if the file was found."""
        rtl, inc = tmp_path / "rtl", tmp_path / "inc"
        rtl.mkdir()
        inc.mkdir()
        for header in (rtl / "beside.vh", inc / "defs.vh"):
            header.write_text(f"assign y = {level};\n", encoding="utf-8")
        if name == "linked.vh":
            try:
                (rtl / name).symlink_to(inc / "defs.vh")
            except OSError:
                pytest.skip("this account cannot create links")
        name = name.format(root=tmp_path.as_posix())
        (rtl / "top.v").write_text(f'module top(output y);\n`include "{name}"\nendmodule\n', encoding="utf-8")
        assert open_tristate.floats(tmp_path, ['read_verilog -sv "rtl/top.v"']) is floating

    @pytest.mark.parametrize("name", ["../data/small.hex", "{root}/data/small.hex", "missing.hex"])
    def test_a_memory_file_is_left_to_yosys(self, tmp_path: Path, name: str):
        name = name.format(root=tmp_path.as_posix())
        (tmp_path / "top.v").write_text(
            f'module top(output y);\nreg m[0:0]; initial $readmemh("{name}", m);\nassign y = m[0];\nendmodule\n', encoding="utf-8"
        )
        assert open_tristate.floats(tmp_path, ["read_verilog -sv top.v"]) is False

    def test_legitimate_local_include_and_readmem_allowed(self, tmp_path: Path):
        sub = tmp_path / "inc"
        sub.mkdir()
        (sub / "defs.vh").write_text("assign y = en ? d : 1'bz;\n", encoding="utf-8")
        (tmp_path / "init.hex").write_text("00\n", encoding="utf-8")
        (tmp_path / "top.v").write_text(
            'module top(input en, input d, output y);\n'
            '  reg [7:0] mem [0:0];\n'
            '  initial begin $display("http://example.com"); $readmemh("init.hex", mem); end\n'
            '  `include "inc/defs.vh"\n'
            'endmodule\n',
            encoding="utf-8",
        )
        assert open_tristate.floats(tmp_path, ["read_verilog -sv top.v"]) is True

    def test_combinational_tristate_cycle_raises_value_error(self):
        # Cycle on internal floating nets 4 <-> 5 feeding output pin 2.
        module = {
            "ports": {"y": {"direction": "output", "bits": [2]}, "s": {"direction": "input", "bits": [3]}},
            "netnames": {},
            "cells": {
                "m0": {
                    "type": "$mux",
                    "parameters": {"WIDTH": open_tristate.ONE},
                    "port_directions": {"A": "input", "B": "input", "S": "input", "Y": "output"},
                    "connections": {"A": ["z"], "B": [4], "S": [3], "Y": [2]},
                },
                "m1": {
                    "type": "$mux",
                    "parameters": {"WIDTH": open_tristate.ONE},
                    "port_directions": {"A": "input", "B": "input", "S": "input", "Y": "output"},
                    "connections": {"A": ["z"], "B": [5], "S": [3], "Y": [4]},
                },
                "m2": {
                    "type": "$mux",
                    "parameters": {"WIDTH": open_tristate.ONE},
                    "port_directions": {"A": "input", "B": "input", "S": "input", "Y": "output"},
                    "connections": {"A": ["z"], "B": [4], "S": [3], "Y": [5]},
                },
            },
        }
        with pytest.raises(ValueError, match="loop"):
            open_tristate.tristate(module)

    def test_resolve_rejects_invalid_top(self, tmp_path: Path):
        (tmp_path / "s0.v").write_text("module top(output y); assign y = 1'bz; endmodule\n", encoding="utf-8")
        with pytest.raises(ValueError, match="invalid top"):
            open_tristate.resolve("yosys", tmp_path, ["read_verilog -sv s0.v"], "top; exec -- id")


# ---------------------------------------------------------------------------
# 5. V-SEC-09: JEDEC OOM bombs & MAX V image bugs
# ---------------------------------------------------------------------------


class TestJedecAndMaxVHardening:
    @staticmethod
    def _wrap_jedec(body_ascii: str) -> bytes:
        body = b"\x02" + body_ascii.encode("ascii") + b"\x03"
        return body + f"{sum(body) & 65535:04X}\n".encode("ascii")

    def test_open_pld_blocks_15byte_jedec_oom_bomb(self):
        bomb = self._wrap_jedec("QF999999999*F0*")
        with pytest.raises(ValueError, match="exceeds limit|out of range"):
            open_pld.read_jedec(bomb)

        huge_digits = self._wrap_jedec("QF" + "9" * 60 + "*F0*")
        with pytest.raises(ValueError, match="exceeds limit"):
            open_pld.read_jedec(huge_digits)

        zero_fuses = self._wrap_jedec("QF0*F0*")
        with pytest.raises(ValueError, match="out of range"):
            open_pld.read_jedec(zero_fuses)

    def test_open_pld_valid_jedec_roundtrip(self):
        dev = open_pld.Device("XC9536XL-VQ44")
        bits = [0] * dev.count
        bits[0] = 1
        bits[100] = 1
        raw = open_pld.write_jedec(dev, bits)
        decoded, part = open_pld.read_jedec(raw)
        assert decoded == bits
        assert part == dev.part

    def test_openfpga_verify_blocks_jedec_oom_bomb(self):
        mini_db = """device xc2c32a {
\tchip xc2c32a_chip;
\tbond vq44 = vq44_bond;
}
chip xc2c32a_chip {
\timux_width 1;
\tio IOB_C0B0MC0 = 0;
\tbstile MC_BITS {
\t\tOE_MUX: R0.F0.B0
\t\t\t0: GND
\t\t\t1: VCC
\t}
\tbstile GLOBAL_BITS {
\t\tDGE_ENABLE: R0.F0.B0
\t\t\t0: 0
\t\t\t1: 1
\t}
\tbstile IMUX_BITS {
\t\tIM[0].MUX: R0.F0.B0
\t\t\t0: VCC
\t}
\tjedtile GLOBAL_BITS { DGE_ENABLE[0] }
}
bond vq44_bond {
\tpin P1 = IOB_C0B0MC0;
}
jedtile MC_BITS_SMALL { OE_MUX[0] }
"""
        bomb = b"N DEVICE XC2C32A-6-VQ44*\nQF999999999*\n"
        with pytest.raises(ValueError, match="exceeds limit|out of range|wrong size"):
            openfpga_verify.CoolRunner(mini_db, "XC2C32A-6-VQ44", bomb)

        missing_qf = b"N DEVICE XC2C32A-6-VQ44*\n"
        with pytest.raises(ValueError, match="missing JEDEC QF"):
            openfpga_verify.CoolRunner(mini_db, "XC2C32A-6-VQ44", missing_qf)

        non_ascii_gp = b"index value comment\n\xff\xfe\n"
        with pytest.raises(ValueError, match="non-ASCII"):
            openfpga_verify.GreenPak("SLG46140V", non_ascii_gp)

    @staticmethod
    def _signed_pof(payload_without_crc: bytes) -> bytes:
        return payload_without_crc + struct.pack("<H", maxv_image.checksum(payload_without_crc))

    def test_maxv_read_pof_oob_and_malformed_inputs(self):
        # 14-byte valid-CRC POF with huge packet count -> ImageError (not struct.error)
        huge_count = self._signed_pof(b"POF\0" + struct.pack("<II", 0x10000, 999999))
        with pytest.raises(maxv_image.ImageError):
            maxv_image.read_pof(huge_count)

        # Packet header declaring OOB payload size
        oob_size = self._signed_pof(b"POF\0" + struct.pack("<II", 0x10000, 1) + struct.pack("<HI", 2, 0xFFFFFFFF))
        with pytest.raises(maxv_image.ImageError):
            maxv_image.read_pof(oob_size)

        # Truncated packet header (count=2 but only 1 packet fits)
        trunc_hdr = self._signed_pof(b"POF\0" + struct.pack("<II", 0x10000, 2) + struct.pack("<HI", 2, 0))
        with pytest.raises(maxv_image.ImageError):
            maxv_image.read_pof(trunc_hdr)

        # Non-ASCII packet 2 -> ImageError (not UnicodeDecodeError)
        body = (
            b"POF\0"
            + struct.pack("<II", 0x10000, 3)
            + struct.pack("<HI", 2, 3)
            + b"\xff\xfe\x00"
            + struct.pack("<HI", 17, 12)
            + b"\x00" * 12
            + struct.pack("<HI", 8, 2)
        )
        with pytest.raises(maxv_image.ImageError):
            maxv_image.read_pof(self._signed_pof(body))

    def test_maxv_mux_cycle_and_depth_cap(self):
        die = maxv_image.Die("240z")
        table = maxv_image.package("5M240ZT100C5")
        zeros = {f for f in range(die.size) if die.marker(f)} | die.base
        dec = maxv_image.Decoder(die, table, zeros)

        # Find two c4/r4 muxes that point to each other (or construct a cycle via active fuses).
        cycle = None
        for (blk_a, idx_a), inputs_a in die.muxes.items():
            if not blk_a.startswith(("c4 ", "r4 ")):
                continue
            for name_a, target_a in inputs_a.items():
                if not target_a or target_a[0] not in "cr":
                    continue
                x_b, y_b, idx_b_s = target_a[1:].split(".")
                blk_b, idx_b = f"{target_a[0]}4 {x_b}.{y_b}", int(idx_b_s)
                inputs_b = die.muxes.get((blk_b, idx_b), {})
                ax, ay = blk_a.split()[1].split(".")
                back_node = f"{blk_a[0]}{ax}.{ay}.{idx_a}"
                for name_b, target_b in inputs_b.items():
                    if target_b == back_node:
                        cycle = (blk_a, idx_a, name_a, blk_b, idx_b, name_b)
                        break
                if cycle:
                    break
            if cycle:
                break
        assert cycle is not None, "Expected at least one reversible c4/r4 mux pair in 240z"
        blk_a, idx_a, name_a, blk_b, idx_b, name_b = cycle

        def select_mux(blk: str, idx: int, name: str):
            s = dec.active.setdefault(blk, set())
            if name[0] in "di":
                s.add(f"i{idx}.{name}")
            else:
                s.add(f"i{idx}.4.{name[0]}")
                s.add(f"i{idx}.3.{name[1]}")

        select_mux(blk_a, idx_a, name_a)
        select_mux(blk_b, idx_b, name_b)
        with pytest.raises(maxv_image.ImageError, match="Routing cycle"):
            dec.mux(blk_a, idx_a)

        # Depth cap guard directly
        deep_seen = tuple((f"c4 0.{i}", i) for i in range(maxv_image.MAX_MUX_DEPTH))
        with pytest.raises(maxv_image.ImageError, match="depth limit"):
            dec.mux(blk_a, idx_a, seen=deep_seen)

    def test_maxv_lut_chain_zero_no_infinite_loop(self):
        die = maxv_image.Die("240z")
        table = maxv_image.package("5M240ZT100C5")
        zeros = {f for f in range(die.size) if die.marker(f)} | die.base
        # Clear lut_chain.off on lc 2.1.0 (unprogrammed = enabled chain).
        zeros.discard(die.fuse["lc 2.1.0"]["lut_chain.off"])
        dec = maxv_image.Decoder(die, table, zeros)
        with pytest.raises(maxv_image.ImageError, match="no preceding LUT"):
            dec.lut("2.1.0")

    def test_maxv_fast_41_pads_no_index_error(self):
        # Right-edge n=6 pads on 240z & 570z must raise ImageError, never IndexError.
        for die_name, part, right_pad in (
            ("240z", "5M240ZT100C5", "8.1.6"),
            ("570z", "5M570ZT100C5", "13.1.6"),
        ):
            die = maxv_image.Die(die_name)
            table = maxv_image.package(part)
            zeros = {f for f in range(die.size) if die.marker(f)} | die.base
            dec = maxv_image.Decoder(die, table, zeros)
            with pytest.raises(maxv_image.ImageError, match="fast output is not supported"):
                dec.fast(right_pad)

        # 240z left-edge pads lacking output6.0 (e.g. 1.1.4..6) must resolve as left-side pads cleanly.
        die240 = maxv_image.Die("240z")
        table240 = maxv_image.package("5M240ZT100C5")
        zeros240 = {f for f in range(die240.size) if die240.marker(f)} | die240.base
        dec240 = maxv_image.Decoder(die240, table240, zeros240)
        for place in ("1.1.4", "1.1.5", "1.1.6", "1.2.4", "1.3.4", "1.3.5"):
            net = dec240.fast(place)
            assert net.startswith(("c_2_", "r_2_")), f"Unexpected fast net for {place}: {net}"

    def test_maxv_valid_sample_decodes_cleanly(self):
        sample = ROOT / "results/open-maxv/samples/5M240ZT100C5_counter.pof"
        part, text, state = maxv_image.decode(sample.read_bytes())
        assert part == "5M240ZT100C5"
        assert "module lr_image(" in text
        assert state


# ---------------------------------------------------------------------------
# 6 & 7. Website worker & Release CI hardening checks
# ---------------------------------------------------------------------------


class TestWebAndReleaseHardening:
    def test_release_workflow_mimalloc_and_msys2_gpg_verification(self):
        wf = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        assert "fetch_sources.sh --src \"$HOME/fpgaflow-src\" mimalloc" in wf
        assert "archive_upstreams.py --src \"$HOME/fpgaflow-src\" --windows" in wf
        assert "curl --proto =https --proto-redir =https" in wf
        assert "--homedir /etc/pacman.d/gnupg" in wf
        assert "VALIDSIG" in wf
        assert "TRUST_FULLY|TRUST_ULTIMATE" in wf
        assert "BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG" in wf

    def test_no_unused_libgtk3_and_yosys_minimal_flags(self):
        lock = (ROOT / "gui/Cargo.lock").read_text(encoding="utf-8")
        assert not re.search(r'^name = ".*(?:gtk|gdk).*"', lock, re.M)
        for rel in (
            ".github/workflows/source.yml",
            ".github/workflows/release.yml",
            "scripts/build_linux_backend.sh",
            "scripts/ci_cache_key.py",
            "docs/install.md",
        ):
            assert "libgtk-3-dev" not in (ROOT / rel).read_text(encoding="utf-8"), rel
        for rel in ("scripts/build_win64_backend.sh", "scripts/build_linux_backend.sh"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            for flag in (
                "-DYOSYS_WITHOUT_READLINE=ON",
                "-DYOSYS_WITHOUT_EDITLINE=ON",
                "-DYOSYS_WITHOUT_LIBFFI=ON",
                "-DYOSYS_WITHOUT_TCL=ON",
            ):
                assert flag in text, (rel, flag)

    def test_windows_notices_nested_dll_and_shadowing_audit(self, tmp_path: Path):
        import csv
        import windows_notices as notices
        import windows_sources as sources

        stage = tmp_path / "stage"
        prefix = tmp_path / "mingw64"
        owners = {"iverilog.exe": "iverilog", "zlib1.dll": "zlib", "ghdl.exe": "ghdl-mcode", "libnested.dll": "nested-pkg"}
        for name, pkg in owners.items():
            base = (stage / "toolchain/lib/ivl") if name == "libnested.dll" else (stage / "toolchain/bin")
            pbase = (prefix / "lib/ivl") if name == "libnested.dll" else (prefix / "bin")
            base.mkdir(parents=True, exist_ok=True)
            pbase.mkdir(parents=True, exist_ok=True)
            (base / name).write_text(name, encoding="utf-8")
            (pbase / name).write_text(name, encoding="utf-8")
            lic = prefix / "share/licenses" / pkg
            lic.mkdir(parents=True, exist_ok=True)
            (lic / "COPYING").write_text(pkg, encoding="utf-8")

        def fake_output(*cmd):
            if cmd[:2] == ("pacman", "-Qo"):
                fname = cmd[2].rsplit("/", 1)[1]
                return f"{cmd[2]} is owned by {notices.PREFIX}{owners[fname]} 1.0-1"
            return "Licenses        : spdx:Zlib"

        with patch.object(notices, "output", fake_output):
            notices.collect(stage, prefix)
            with (stage / "licenses/msys2/PACKAGES.csv").open(encoding="utf-8", newline="") as fh:
                rows = {r["file"]: r for r in csv.DictReader(fh)}
            assert {"iverilog.exe", "zlib1.dll", "ghdl.exe", "lib/ivl/libnested.dll"} == set(rows)

            # A mismatched shadowing DLL under toolchain/lib/ivl/ must fail.
            (stage / "toolchain/lib/ivl/zlib1.dll").write_text("stale shadow", encoding="utf-8")
            with pytest.raises(SystemExit, match="Shadowing DLL mismatch"):
                notices.collect(stage, prefix)
            (stage / "toolchain/lib/ivl/zlib1.dll").unlink()
            notices.collect(stage, prefix)

        # windows_sources handles absent optional packages, matches staged versions, and catches version drift.
        present_min = {f"{sources.PREFIX}iverilog": "1.0-1", f"{sources.PREFIX}ghdl-mcode": "1.0-1"}
        with patch.object(sources, "installed_version", side_effect=present_min.get):
            assert [s[0] for s in sources.selected_packages()] == ["iverilog", "ghdl-mcode"]
            assert [(s[0], s[3]) for s in sources.selected_packages(stage)] == [("iverilog", "1.0-1"), ("ghdl-mcode", "1.0-1")]
        drifted = {**present_min, f"{sources.PREFIX}iverilog": "1.0-2"}
        with patch.object(sources, "installed_version", side_effect=drifted.get):
            with pytest.raises(SystemExit, match="Version drift"):
                sources.selected_packages(stage)
        present_full = {**present_min, f"{sources.PREFIX}readline": "8.3-1", f"{sources.PREFIX}termcap": "1.3.1-7"}
        with patch.object(sources, "installed_version", side_effect=present_full.get):
            assert [s[0] for s in sources.selected_packages()] == ["iverilog", "ghdl-mcode", "readline", "termcap"]

    def test_linux_udev_rules_file_coverage(self):
        assert not (ROOT / "scripts/99-logicrook-fpga.rules").exists()
        rules = (ROOT / "scripts/70-logicrook-fpga.rules").read_text(encoding="utf-8")
        assert 'TAG+="uaccess"' in rules
        for token in ('"0403"', '"6001"', '"6010"', '"6011"', '"6014"', '"10c4"', '"1a86"', "CMSIS-DAP", '"1443"'):
            assert token in rules, token
        win_builder = (ROOT / "scripts/build_win64_backend.sh").read_text(encoding="utf-8")
        assert 'vvp.exe requires /mingw64/bin/$dll' in win_builder
        assert 'dll_out="$(objdump -p "$bin")" || die' in win_builder
        lin_builder = (ROOT / "scripts/build_linux_backend.sh").read_text(encoding="utf-8")
        assert 'dyn_out="$(readelf -d "$bin")"' in lin_builder
        assert lin_builder.index('if [ "$SKIP_BACKEND" = 0 ]') < lin_builder.index('libtrellis.so')
        pkg_sh = (ROOT / "scripts/package_release.sh").read_text(encoding="utf-8")
        assert 'python3 is required for Windows DLL shadowing audit' in pkg_sh
        assert 'PurePosixPath(name.replace("\\\\", "/")).name.startswith("libtrellis.so")' in pkg_sh
        inst_sh = (ROOT / "scripts/install.sh").read_text(encoding="utf-8")
        assert 'if paths_overlap "$ROOT" "$PREFIX"; then' in inst_sh
        assert '[ -f "$BUILDER" ] && [ -x "$BUILDER" ]' in inst_sh
        assert '[ ! -L "$LOGICAL_STAGE" ]' in inst_sh
        assert 'python3 is required to validate symlinks in bundle' in inst_sh

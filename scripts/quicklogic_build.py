#!/usr/bin/env python3
"""Build a QuickLogic EOS S3 eFPGA bitstream from Verilog.

Runs on x86-64 Linux or WSL with the tools from scripts/setup_quicklogic.py.
The part, top, pin file, clocks, sources and output directory are all explicit.
Exit codes: 0 image exported, 1 refused or failed, 3 timing not met. No image
is exported unless the exit code is 0.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

# Orderable names come from f4pga's part_db.yml. EOS-S3-<package> names the
# package directly. It is the only spelling for PU64, which upstream supports
# without listing an orderable name.
PARTS = {f"EOS-S3-{p}": p for p in ("PD64", "PU64", "WR42")}
PARTS.update({f"EOS3{k}512-{s}": p for k in ("FF", "FLF", "CF", "CLF")
              for s, p in (("PDN64", "PD64"), ("WRN42", "WR42"))})
IMAGE_BYTES = 75960
LOCK = Path(__file__).resolve().parents[1] / "lib/quicklogic_lock.tsv"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")
LATCH_CELLS = {"$dlatch", "$adlatch", "$dlatchsr", "$_DLATCH_P_", "$_DLATCH_N_"}
RAM_MEM_BASE = {
    "X33Y2": 0x40018000,
    "X33Y16": 0x40019000,
    "X1Y30": 0x4001A000,
    "X18Y30": 0x4001B000,
}
VPR_BASE_ARGS = (
    "--max_router_iterations", "500",
    "--routing_failure_predictor", "off",
    "--router_high_fanout_threshold", "-1",
    "--constant_net_method", "route",
    "--place_delay_model", "delta_override",
    "--router_lookahead", "extended_map",
    "--allow_dangling_combinational_nodes", "on",
    "--route_chan_width", "100",
    "--clock_modeling", "route",
    "--check_route", "quick",
    "--strict_checks", "off",
    "--disable_errors", "check_unbuffered_edges:check_route",
    "--congested_routing_iteration_threshold", "0.8",
    "--incremental_reroute_delay_ripup", "on",
    "--base_cost_type", "delay_normalized_length_bounded",
    "--bb_factor", "10",
    "--initial_pres_fac", "4.0",
    "--check_rr_graph", "off",
    "--pack_high_fanout_threshold", "PB-LOGIC:18",
    "--device", "ql-eos-s3",
)
VPR_SUPPRESSED_WARNINGS = (
    "sum_pin_class:check_unbuffered_edges:load_rr_indexed_data_T_values:"
    "check_rr_node:trans_per_R:check_route:set_rr_graph_tool_comment"
)

# Streamlined EOS-S3 Yosys synthesis script:
# - Emulates register initial value 1 via NOT-gate push-back (dfflegalize -cell ... 0)
#   before synth_quicklogic's ffs_map.v discards init attributes (logic_cell_macro models
#   power-up state 0 via `initial QZ_r <= 1'b0`).
# - Rewrites negedge BRAM clocks (CLK1S_*/CLK2S_* == 1) by inserting a fabric inverter
#   before ram_map.v (which ignores CLK1S_*/CLK2S_*), and refuses inverted flush polarity.
# - Loads/runs the 8,500-line ram_map.v ONLY when the design actually instantiates a BRAM,
#   and skips writing/re-reading unused _synth.v.
FAST_SYNTH_TCL = r"""
yosys -import
plugin -i ql-iob
plugin -i ql-qlf
yosys -import

read_verilog -lib -specify +/quicklogic/pp3/cells_sim.v
read_verilog -lib -specify $::env(TECHMAP_PATH)/cells_sim.v

yosys hierarchy -check -top $::env(TOP)
yosys proc
yosys flatten
yosys dfflegalize -cell \$_DFF_P_ 0 -cell \$_DFF_N_ 0 -cell \$_DFFE_PP_ 0 -cell \$_DFFE_NP_ 0 \
            -cell \$_DFF_PP0_ 0 -cell \$_DFF_PP1_ 0 -cell \$_DFF_NP0_ 0 -cell \$_DFF_NP1_ 0 \
            -cell \$_DFFE_PP0P_ 0 -cell \$_DFFE_PP1P_ 0 -cell \$_DFFE_NP0P_ 0 -cell \$_DFFE_NP1P_ 0 \
            -cell \$_DFFSR_PPP_ 0 -cell \$_DFFSR_NPP_ 0 -cell \$_DFFSRE_PPPP_ 0 -cell \$_DFFSRE_NPPP_ 0 \
            -cell \$_SDFF_PP0_ 0 -cell \$_SDFF_PP1_ 0 -cell \$_SDFFE_PP0P_ 0 -cell \$_SDFFE_PP1P_ 0
yosys synth_quicklogic -family pp3 -top $::env(TOP)

proc max {a b} { if {$a > $b} { return $a } else { return $b } }
proc min {a b} { if {$a < $b} { return $a } else { return $b } }
proc get_used_c_frag {} {
    set used_c_frag [get_count -cells t:mux8x0 t:LUT4 t:logic_cell_macro]
    set used_t_frag [get_count -cells t:mux4x0 t:LUT2 t:LUT3]
    return [expr $used_c_frag + int(ceil($used_t_frag / 2.0))]
}
proc get_used_f_frag {} {
    return [get_count -cells t:inv t:mux2x0 t:LUT1 t:logic_cell_macro]
}

yosys plugin -i design_introspection
yosys -import
set max_logic 891
set target_logic [expr int($max_logic * 0.90)]
set used_c_frag [get_used_c_frag]
if {$used_c_frag > $target_logic} {
    set required_frags [expr 2 * ($used_c_frag - $target_logic)]
    set free_f_frag [expr $target_logic - [get_used_f_frag]]
    if {$free_f_frag > 0} {
        set sel_count [min $required_frags $free_f_frag]
        yosys techmap -map $::env(TECHMAP_PATH)/lut3tomux2.v t:LUT3 %R$sel_count
    }
}
set used_c_frag [get_used_c_frag]
if {$used_c_frag > $target_logic} {
    set required_frags [expr 2 * ($used_c_frag - $target_logic)]
    set free_f_frag [expr $target_logic - [get_used_f_frag]]
    if {$free_f_frag > 0} {
        set sel_count [min $required_frags $free_f_frag]
        yosys techmap -map $::env(TECHMAP_PATH)/lut2tomux2.v t:LUT2 %R$sel_count
    }
}
set used_c_frag [get_used_c_frag]
if {$used_c_frag > $target_logic} {
    set required_frags [expr 2 * ($used_c_frag - $target_logic)]
    set free_f_frag [expr $target_logic - [get_used_f_frag]]
    if {$free_f_frag >= 3} {
        set sel_count [min $required_frags [expr int(floor($free_f_frag / 3.0))]]
        set mux4_count [get_count -cells t:mux4x0]
        if {$mux4_count < $sel_count} {
            set map_count [expr $sel_count - $mux4_count]
            yosys techmap -map $::env(TECHMAP_PATH)/lut2tomux4.v t:LUT2 %R$map_count
        }
        yosys techmap -map $::env(TECHMAP_PATH)/mux4tomux2.v t:mux4x0 %R$sel_count
    }
}
set used_c_frag [get_used_c_frag]
if {$used_c_frag > $target_logic} {
    set required_frags [expr 2 * ($used_c_frag - $target_logic)]
    set free_f_frag [expr $target_logic - [get_used_f_frag]]
    if {$free_f_frag >= 7} {
        set sel_count [min $required_frags [expr int(floor($free_f_frag / 7.0))]]
        yosys techmap -map $::env(TECHMAP_PATH)/mux8tomux2.v t:mux8x0 %R$sel_count
    }
}

if { $::env(PCF_FILE) != "" && $::env(PINMAP_FILE) != ""} {
    quicklogic_iob $::env(PCF_FILE) $::env(PINMAP_FILE)
}

set ram_count [get_count -cells t:ram8k_2x1_cell_macro]
if {$ram_count > 0} {
    read_verilog -lib -specify $::env(DEVICE_CELLS_SIM)
    write_json pre_ram.json
    exec $::env(PYTHON3) $::env(RAM_FIX_SCRIPT) pre_ram.json post_ram.json
    if {[file exists post_ram.json]} {
        design -reset
        read_json post_ram.json
    }
}

select -set consts t:logic_0 t:logic_1
techmap -map $::env(TECHMAP_PATH)/cells_map.v @consts
techmap -map $::env(TECHMAP_PATH)/cells_map.v
if {$ram_count > 0} {
    techmap -map $::env(DEVICE_CELLS_MAP)
}

opt_expr -undriven
opt_clean
setundef -zero -params
write_json $::env(OUT_JSON).org.json
exec $::env(PYTHON3) $::env(POST_SYNTH_SCRIPT) $::env(OUT_JSON).org.json $::env(OUT_JSON) $::env(SYNTH_JSON)

design -reset
read_json $::env(SYNTH_JSON)
opt_clean
write_blif -attr -cname -param -true VCC VCC -false GND GND -undef VCC VCC $::env(OUT_EBLIF)
"""

# Rewrites negedge BRAM clocks (CLK1S_*/CLK2S_* == 1) on ram8k_2x1_cell_macro
# by inserting fabric `inv` cells before ram_map.v drops the polarity pins.
RAM_FIX_SCRIPT = r"""
import json, sys
from pathlib import Path

in_path, out_path = Path(sys.argv[1]), Path(sys.argv[2])
data = json.loads(in_path.read_text())
changed = False

for mname, mod in data.get("modules", {}).items():
    cells = mod.get("cells", {})
    # Identify logic_0 / logic_1 driver nets
    gnd_bits, vcc_bits = {"0"}, {"1"}
    for c in cells.values():
        if c["type"] == "logic_0":
            for b in c["connections"].get("a", []) + c["connections"].get("A", []):
                gnd_bits.add(b)
        elif c["type"] == "logic_1":
            for b in c["connections"].get("a", []) + c["connections"].get("A", []):
                vcc_bits.add(b)

    max_bit = 1
    for w in mod.get("netnames", {}).values():
        for b in w.get("bits", []):
            if isinstance(b, int) and b > max_bit:
                max_bit = b
    for c in cells.values():
        for bl in c.get("connections", {}).values():
            for b in bl:
                if isinstance(b, int) and b > max_bit:
                    max_bit = b

    inv_cache = {}
    new_cells = {}
    for cname, cell in cells.items():
        if cell["type"] != "ram8k_2x1_cell_macro":
            continue
        conns = cell["connections"]
        for fport in ("ASYNC_FLUSH_S0", "ASYNC_FLUSH_S1"):
            fbits = conns.get(fport, [])
            if fbits and any(b not in gnd_bits for b in fbits):
                sys.stderr.write(f"RAM_POLARITY_REFUSED:{fport}\n")
                sys.exit(2)
        for sport, cport in (
            ("CLK1S_0", "CLK1_0"), ("CLK2S_0", "CLK2_0"),
            ("CLK1S_1", "CLK1_1"), ("CLK2S_1", "CLK2_1"),
        ):
            sbits = conns.get(sport, [])
            if not sbits or all(b in gnd_bits for b in sbits):
                continue
            if not all(b in vcc_bits for b in sbits):
                sys.stderr.write(f"RAM_POLARITY_REFUSED:{sport}\n")
                sys.exit(2)
            cbits = conns.get(cport, [])
            if len(cbits) != 1 or not isinstance(cbits[0], int):
                sys.stderr.write(f"RAM_POLARITY_REFUSED:{sport}\n")
                sys.exit(2)
            clk_bit = cbits[0]
            if clk_bit not in inv_cache:
                max_bit += 1
                inv_bit = max_bit
                inv_name = f"$lr_ram_clkinv_{len(inv_cache)}"
                new_cells[inv_name] = {
                    "hide_name": 1,
                    "type": "inv",
                    "parameters": {},
                    "attributes": {},
                    "port_directions": {"A": "input", "Q": "output"},
                    "connections": {"A": [clk_bit], "Q": [inv_bit]},
                }
                inv_cache[clk_bit] = inv_bit
            conns[cport] = [inv_cache[clk_bit]]
            conns[sport] = ["0"]
            changed = True
    if new_cells:
        cells.update(new_cells)

if changed:
    out_path.write_text(json.dumps(data))
"""

# Runs yosys_fixup_cell_names and yosys_split_inouts in one Python process.
POST_SYNTH_SCRIPT = r"""
import runpy, sys
org_json, out_json, synth_json = sys.argv[1:4]
sys.argv = ["yosys_fixup_cell_names", org_json, out_json]
runpy.run_module("f4pga.utils.quicklogic.yosys_fixup_cell_names", run_name="__main__")
sys.argv = ["yosys_split_inouts", "-i", out_json, "-o", synth_json]
runpy.run_module("f4pga.utils.yosys_split_inouts", run_name="__main__")
"""

# Runs inside the toolchain's Python 3.7 environment to generate placement
# constraints and all three IOMUX formats in one process.
CONSTRAINTS_STAGE = r"""
import io, runpy, sys
from pathlib import Path

top, pcf, pinmap, clkmap = sys.argv[1:5]

def call_module(mod, argv, out_path=None, binary=False):
    saved_argv, saved_stdout = sys.argv, sys.stdout
    try:
        sys.argv = [mod, *argv]
        if out_path is None:
            runpy.run_module(mod, run_name="__main__")
        elif binary:
            buf = io.BytesIO()
            sys.stdout = io.TextIOWrapper(buf, encoding="latin1")
            runpy.run_module(mod, run_name="__main__")
            sys.stdout.flush()
            Path(out_path).write_bytes(buf.getvalue())
        else:
            with open(out_path, "w") as out:
                sys.stdout = out
                runpy.run_module(mod, run_name="__main__")
    finally:
        sys.argv, sys.stdout = saved_argv, saved_stdout

call_module("f4pga.utils.quicklogic.pp3.create_ioplace",
            ["--pcf", pcf, "--blif", f"{top}.eblif", "--map", pinmap,
             "--net", f"{top}.net", "-o", f"{top}_io.place"])
call_module("f4pga.utils.quicklogic.pp3.create_place_constraints",
            ["--blif", f"{top}.eblif", "--map", clkmap,
             "-i", f"{top}_io.place", "-o", f"{top}_constraints.place"])
for fmt, ext in (("jlink", "jlink"), ("openocd", "openocd"), ("binary", "bin")):
    call_module("f4pga.utils.quicklogic.pp3.eos-s3.iomux_config",
                ["--eblif", f"{top}.eblif", "--pcf", pcf, "--map", pinmap,
                 f"--output-format={fmt}"],
                out_path=f"{top}_iomux.{ext}", binary=(fmt == "binary"))
"""

# Runs inside the toolchain's Python 3.7 environment using a compact bit-indexed
# ql732b cache (built once if missing) for ~10x faster assembly, disassembly,
# readback verification, bitstream-to-Verilog decoding (including PB-RAM with
# polarity + INIT from ram.mem, PB-MULT, BIDIR inout gpio_cell_macro interface
# pins, and SDIOMUX FBIO_* pins), and export of .bin / _bit.h / .jlink / .openocd.
BITSTREAM_STAGE = r"""
import csv, inspect, os, pickle, re, runpy, struct, sys, textwrap
from pathlib import Path
import fasm
from quicklogic_fasm.qlfasm import load_quicklogic_database, get_db_dir, QL732BAssembler
from f4pga.utils.quicklogic.pp3 import fasm2bels as f2b_mod
from f4pga.utils.quicklogic.pp3 import verilogmodule as vm_mod
from f4pga.utils.quicklogic.pp3.verilogmodule import VModule, VerilogIO, Wire
from f4pga.utils.quicklogic.pp3.data_structs import Loc

top, package, pcf_path, pinmap_path, phy_db_path, cache_primary, cache_fallback = sys.argv[1:8]
db_dir = get_db_dir("ql-eos-s3")
default_bit_bytes = (db_dir / "default_bitstream.bin").read_bytes()

MEM_BASE = {
    "X18Y30": 0x4001B000,
    "X1Y30":  0x4001A000,
    "X33Y2":  0x40018000,
    "X33Y16": 0x40019000,
}

def build_fast_index():
    db = load_quicklogic_database(db_dir)
    asm = QL732BAssembler(db)
    c2b = {}
    for wlidx in range(asm.MAXWL // 2 - 1, -1, -1):
        for bitnum in range(asm.BANKNUMBITS):
            w = (asm.MAXWL // 2 - 1 - wlidx) * asm.BANKNUMBITS + bitnum
            for bank in range(asm.NUMOFBANKS):
                bidx = asm.calc_bitidx(bank, bitnum)
                if bidx == -1:
                    continue
                wl = wlidx + (asm.MAXWL // 2 if bank >= asm.NUMOFBANKS // 2 else 0)
                c2b[(wl, bidx)] = (w, 1 << bank)
    by_sig, pos_trig, neg_only = {}, {}, []
    for feat in db:
        cs, trig, ok = [], None, True
        for c in feat.coords:
            wm = c2b.get((c.x, c.y))
            if wm is None:
                ok = False
                break
            cs.append((wm[0], wm[1], 1 if c.isset else 0))
            if c.isset and trig is None:
                trig = wm
        if not ok:
            continue
        ct = tuple(cs)
        by_sig[feat.signature] = ct
        if trig is not None:
            pos_trig.setdefault(trig, []).append((feat.signature, ct))
        else:
            neg_only.append((feat.signature, ct))
    return by_sig, pos_trig, neg_only

loaded = None
for cp in (Path(cache_primary), Path(cache_fallback)):
    if cp.is_file():
        try:
            with cp.open("rb") as fp:
                loaded = pickle.load(fp)
            break
        except Exception:
            loaded = None

if loaded is None:
    loaded = build_fast_index()
    for cp in (Path(cache_primary), Path(cache_fallback)):
        try:
            cp.parent.mkdir(parents=True, exist_ok=True)
            tmp_cp = cp.with_name(f"{cp.name}.{os.getpid()}.tmp")
            with tmp_cp.open("wb") as fp:
                pickle.dump(loaded, fp, protocol=pickle.HIGHEST_PROTOCOL)
            os.replace(tmp_cp, cp)
            break
        except OSError:
            continue

by_sig, pos_trig, neg_only = loaded

def fast_assemble(fasm_file, bit_out, write_mem=False):
    words = list(struct.unpack("<18990I", default_bit_bytes))
    memdict = {}
    for fl in fasm.parse_fasm_filename(fasm_file):
        sf = fl.set_feature
        if sf is None or sf.value == 0:
            continue
        if "RAM.RAM.INIT" in sf.feature:
            tile = sf.feature[:-13]
            base = MEM_BASE[tile]
            val = sf.value
            for i in range(sf.start // 18, (sf.end + 1) // 18):
                memdict[base + i * 4] = val & 0x3FFFF
                val >>= 18
            continue
        ct = by_sig.get(sf.feature)
        if ct is None:
            raise SystemExit(f"UNKNOWN_FASM_FEATURE:{sf.feature}")
        for w, m, isset in ct:
            if isset:
                words[w] |= m
            else:
                words[w] &= ~m
    bit_bytes = struct.pack("<18990I", *words)
    Path(bit_out).write_bytes(bit_bytes)
    if write_mem:
        with open("ram.mem", "w") as out:
            for addr, val in memdict.items():
                out.write(f"0x{addr:08x}:0x{val:08x}\n")
    return words, bit_bytes

def fast_disassemble(words, fasm_out):
    feats = []
    for w, val in enumerate(words):
        v = val
        while v:
            m = v & -v
            v ^= m
            bucket = pos_trig.get((w, m))
            if bucket:
                for sig, ct in bucket:
                    for cw, cm, cis in ct:
                        if bool(words[cw] & cm) != bool(cis):
                            break
                    else:
                        feats.append(sig)
    for sig, ct in neg_only:
        for cw, cm, cis in ct:
            if bool(words[cw] & cm) != bool(cis):
                break
        else:
            feats.append(sig)
    Path(fasm_out).write_text("\n".join(feats) + "\n")
    return feats

def fast_reassemble_plain(fasm_file, bit_out):
    words = list(struct.unpack("<18990I", default_bit_bytes))
    for sig in Path(fasm_file).read_text().splitlines():
        sig = sig.strip()
        if not sig:
            continue
        ct = by_sig.get(sig)
        if ct is None:
            raise SystemExit(f"UNKNOWN_FASM_FEATURE:{sig}")
        for w, m, isset in ct:
            if isset:
                words[w] |= m
            else:
                words[w] &= ~m
    bit_bytes = struct.pack("<18990I", *words)
    Path(bit_out).write_bytes(bit_bytes)
    return words, bit_bytes

# 1. Assemble routed FASM onto the default bitstream (and emit ram.mem if RAM.RAM.INIT present).
words, bit_bytes = fast_assemble(f"{top}.fasm", f"{top}.bit", write_mem=True)

# 2. Disassemble the finished image and reassemble to verify round-trip identity.
dis_lines = fast_disassemble(words, "readback.fasm")
_, reasm_bytes = fast_reassemble_plain("readback.fasm", "readback.bit")
if reasm_bytes != bit_bytes:
    raise SystemExit("READBACK_MISMATCH")

# Read back ram.mem independently (do not trust in-memory memdict) for RAM INIT decoding.
ram_mem_words = {}
ram_mem_path = Path("ram.mem")
if ram_mem_path.is_file():
    for raw in ram_mem_path.read_text().splitlines():
        raw = raw.strip()
        if not raw:
            continue
        a_s, v_s = raw.split(":")
        ram_mem_words[int(a_s, 16)] = int(v_s, 16)

# Map SDIOMUX FBIO indices (0..13 <-> IO_32..IO_45) to PCF port names.
pcf_data = f2b_mod.parse_pcf(pcf_path)
fbio_port_name = {}
with open(pinmap_path, newline="") as pm_fp:
    for row in csv.DictReader(pm_fp):
        if row["type"] == "SDIOMUX" and row["alias"].startswith("IO_"):
            idx = int(row["alias"][3:]) - 32
            if row["name"] in pcf_data:
                fbio_port_name[idx] = pcf_data[row["name"]].replace("(", "[").replace(")", "]")
            elif row["alias"] in pcf_data:
                fbio_port_name[idx] = pcf_data[row["alias"]].replace("(", "[").replace(")", "]")

# 3. Decode the disassembled FASM directly (build FasmLine objects directly
#    instead of re-parsing ~96k feature strings through textX).
with open(phy_db_path, "rb") as fp:
    phy_db = pickle.load(fp)
f2b_mod.db = phy_db
f2b = f2b_mod.Fasm2Bels(phy_db, "eos-s3", package)
_FL, _SF = fasm.FasmLine, fasm.SetFasmFeature
fasmlines = [_FL(set_feature=_SF(feature=s, start=None, end=None, value=1, value_format=None),
                 annotations=None, comment=None) for s in dis_lines]
f2b.parse_fasm_lines(fasmlines)
f2b.resolve_connections()
f2b.resolve_multiloc_cells()
f2b.resolve_global_clock_network()

src = textwrap.dedent(inspect.getsource(VModule.parse_bels))
fixed_src = src.replace(
    "connected_pins = set(element.ios.keys())",
    "connected_pins = {p.split('[')[0] for p in element.ios.keys()}",
).replace(
    "if not len(connected_pins & output_pins):",
    "if element.type != 'ASSP' and not len(connected_pins & output_pins):",
)
assert fixed_src != src, "Upstream VModule.parse_bels changed unexpectedly"
ns = {}
exec(fixed_src, vm_mod.__dict__, ns)

RAM_INV_PINS = {
    "CLK1_0": "CLK1S_0",
    "CLK2_0": "CLK2S_0",
    "ASYNC_FLUSH_0": "ASYNC_FLUSH_S0",
    "CLK1_1": "CLK1S_1",
    "CLK2_1": "CLK2S_1",
    "ASYNC_FLUSH_1": "ASYNC_FLUSH_S1",
}
BIDIR_IFACE_PINS = ("ESEL", "OSEL", "DS", "FIXHOLD", "WPD", "IQCS")

def ram_base_for_loc(loc):
    tkey = f"X{loc.x}Y{loc.y}"
    if tkey in MEM_BASE:
        return MEM_BASE[tkey]
    if loc.x >= 32:
        return 0x40018000 if loc.y < 16 else 0x40019000
    if loc.y >= 28:
        return 0x4001A000 if loc.x < 18 else 0x4001B000
    return None

class FixedVModule(VModule):
    parse_bels = ns["parse_bels"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.sdiomux_ports = []   # (idx, name, direction, in_sig, out_sig, out_en)
        self.ram_init_hex = {}    # loc -> 4608-char hex string from ram.mem

    def parse_bels_extended(self):
        self.parse_bels()

        # Extract SDIOMUX FBIO_* signals from ASSP, then prune ASSP if no other outputs remain.
        fbio_in, fbio_out, fbio_out_en = {}, {}, {}
        assp_out_pins = {
            pin.name.split("[")[0]
            for pin in self.cells_library["ASSP"].pins
            if pin.direction == vm_mod.PinDirection.OUTPUT
        }
        for loc in list(self.elements.keys()):
            elems = self.elements[loc]
            for ekey in list(elems.keys()):
                assp = elems[ekey]
                if assp.type != "ASSP":
                    continue
                for key in list(assp.ios.keys()):
                    m = re.fullmatch(r"(FBIO_(?:In|Out|Out_En|In_En))\[(\d+)\]", key)
                    if not m:
                        continue
                    kind, idx = m.group(1), int(m.group(2))
                    sig = assp.ios.pop(key)
                    if kind == "FBIO_In":
                        fbio_in[idx] = sig
                    elif kind == "FBIO_Out":
                        fbio_out[idx] = sig
                    elif kind == "FBIO_Out_En":
                        fbio_out_en[idx] = sig
                rem_pins = {p.split("[")[0] for p in assp.ios.keys()}
                if not (rem_pins & assp_out_pins):
                    del elems[ekey]
            if not elems:
                del self.elements[loc]

        for idx in sorted(set(fbio_in) | set(fbio_out) | set(fbio_out_en)):
            if idx not in fbio_port_name:
                continue
            pname = fbio_port_name[idx]
            in_sig = fbio_in.get(idx)
            out_sig = fbio_out.get(idx)
            out_en = fbio_out_en.get(idx, "1'b1")  # active-low in SDIOMUX_CELL
            has_in = in_sig is not None
            has_out = (out_en != "1'b1") and (out_sig is not None)
            if has_in and has_out:
                direction = "inout"
            elif has_out:
                direction = "output"
            elif has_in:
                direction = "input"
            else:
                continue
            self.sdiomux_ports.append((idx, pname, direction, in_sig, out_sig, out_en))

        # Emit RAM polarity pins and decode RAM INIT from ram.mem;
        # emit BIDIR interface pins (ESEL/OSEL/DS/FIXHOLD/WPD/IQCS) for inout gpio_cell_macro.
        for loc, elems in self.elements.items():
            for elem in elems.values():
                if elem.type == "RAM":
                    inv_tokens = set()
                    ram_locs = [loc]
                    for m in f2b.multiloccells.values():
                        if m.typ.startswith("RAM") and m.toloc == loc:
                            ram_locs.extend(m.fromlocset)
                    for ram_loc in set(ram_locs):
                        iface = self.interfaces.get(ram_loc, {})
                        for entry in iface.get("RAM", ()):
                            inv_tokens.update(entry.split("__"))
                    for sig, pin in RAM_INV_PINS.items():
                        if pin not in elem.ios:
                            elem.ios[pin] = "1'b1" if sig in inv_tokens else "1'b0"
                    if ram_mem_words:
                        base = ram_base_for_loc(loc)
                        if base is None:
                            for ram_loc in ram_locs:
                                base = ram_base_for_loc(ram_loc)
                                if base is not None:
                                    break
                        if base is not None:
                            init_val = 0
                            has_any = False
                            for i in range(1024):
                                w = ram_mem_words.get(base + i * 4)
                                if w is not None:
                                    has_any = True
                                    init_val |= (w & 0x3FFFF) << (18 * i)
                            if has_any:
                                self.ram_init_hex[loc] = f"{init_val:04608x}"
                elif elem.type == "BIDIR":
                    elem.ios.pop("IQIN", None)
                    inv_tokens = set()
                    for entry in self.interfaces.get(loc, {}).get("BIDIR", ()):
                        inv_tokens.update(entry.split("__"))
                    for pin in BIDIR_IFACE_PINS:
                        if pin not in elem.ios:
                            elem.ios[pin] = "1'b1" if pin in inv_tokens else "1'b0"

    def generate_ios(self):
        super().generate_ios()
        existing_wires = set(self.wires.values())
        for idx, pname, direction, in_sig, out_sig, out_en in self.sdiomux_ports:
            sloc = Loc(x=0, y=100 + idx, z=0)
            self.ios[sloc] = VerilogIO(name=pname, direction=direction, ioloc=sloc)
            if in_sig and in_sig not in existing_wires and not in_sig.startswith("1'b"):
                self.wires[Wire(in_sig, "sdiomux", False)] = in_sig
                existing_wires.add(in_sig)
            if direction == "input":
                self.assigns[in_sig] = pname
            elif direction == "output":
                rhs = out_sig if out_en == "1'b0" else f"(~({out_en})) ? {out_sig} : 1'bz"
                self.assigns[pname] = rhs
            else:  # inout
                self.assigns[pname] = f"(~({out_en})) ? {out_sig} : 1'bz"
                self.assigns[in_sig] = pname

    def form_verilog_element(self, loc, typ, name, parameters):
        entry = super().form_verilog_element(loc, typ, name, parameters)
        if typ == "RAM" and loc in self.ram_init_hex:
            entry = entry.replace(
                f"    ram8k_2x1_cell_macro {name} (",
                f"    ram8k_2x1_cell_macro #(.INIT(18432'h{self.ram_init_hex[loc]})) {name} (",
                1,
            )
        return entry

vmod = FixedVModule(
    f2b.vpr_tile_grid, f2b.vpr_tile_types, f2b.cells_library, pcf_data,
    f2b.belinversions, f2b.interfaces, f2b.designconnections,
    f2b.org_loc_map, f2b.cand_map, f2b.inversionpins, f2b.io_to_fbio,
)
vmod.parse_bels_extended()
Path(f"{top}.bit.v").write_text(vmod.generate_verilog())

# 4. Generate flash/debugger/header outputs in-process.
def run_export(mod, argv):
    saved = sys.argv
    try:
        sys.argv = [mod, *argv]
        runpy.run_module(mod, run_name="__main__")
    finally:
        sys.argv = saved

for mod, out_name in (
    ("quicklogic_fasm.bitstream_to_binary", f"{top}.bin"),
    ("quicklogic_fasm.bitstream_to_header", f"{top}_bit.h"),
    ("quicklogic_fasm.bitstream_to_jlink", f"{top}.jlink"),
    ("quicklogic_fasm.bitstream_to_openocd", f"{top}.openocd"),
):
    run_export(mod, [f"{top}.bit", out_name])
"""


class Refused(Exception):
    pass


def lock_hash():
    # Text mode, so a checkout with CRLF line endings has the same hash.
    return hashlib.sha256(LOCK.read_text().encode()).hexdigest()


def toolchain_env(root):
    env = {key: os.environ[key] for key in ("HOME", "TMPDIR") if key in os.environ}
    env.update(PATH=f"{root}/env/bin:{root}/vtr/bin:/usr/bin:/bin", LANG="C.UTF-8",
               LD_LIBRARY_PATH=f"{root}/tbb/tbb/lib/intel64/gcc4.8", PYTHONNOUSERSITE="1",
               F4PGA_INSTALL_DIR=f"{root}/inst", FPGA_FAM="eos-s3")
    return env


def check_toolchain(root):
    stamp = root / "quicklogic.lock"
    wanted = lock_hash()
    if not stamp.is_file() or stamp.read_text().strip() != wanted:
        raise Refused(f"{root} is not a finished install of this lock file. "
                      "Run scripts/setup_quicklogic.py.")


def read_pins(root, package):
    table = root / f"inst/eos-s3/share/f4pga/arch/ql-eos-s3_wlcsp/pinmap_{package}.csv"
    pins, alias = {}, {}
    with table.open(newline="") as source:
        for row in csv.DictReader(source):
            pins.setdefault(row["name"], set()).add(row["type"])
            alias[row["alias"]] = row["name"]
    return pins, alias


def read_pcf(path, pins, alias, package):
    """Return {port bit: pin}. Only 'set_io port pin' lines are accepted."""
    nets, used = {}, {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        words = re.split(r"#|//", line, maxsplit=1)[0].split()
        if not words:
            continue
        where = f"{path.name}:{number}"
        if len(words) != 3 or words[0] != "set_io":
            raise Refused(f"{where}: expected 'set_io <port> <pin>'")
        net, pin = words[1], alias.get(words[2], words[2])
        if pin not in pins:
            raise Refused(f"{where}: {words[2]} is not a user pin of {package}")
        if net in nets:
            raise Refused(f"{where}: {net} is constrained twice")
        if pin in used:
            raise Refused(f"{where}: {pin} is already used by {used[pin]}")
        nets[net], used[pin] = pin, net
    if not nets:
        raise Refused(f"{path.name}: no pin assignments")
    return nets


def read_clock(text):
    name, _, value = text.rpartition("=")
    try:
        mhz = float(value)
    except ValueError:
        mhz = 0
    if not re.fullmatch(r"[A-Za-z_][\w$.]*(\[\d+\])?", name) or not math.isfinite(mhz) or mhz <= 0:
        raise Refused(f"--clock {text}: expected NAME=MHZ")
    return name, mhz


def run(command, work, env, log, timeout):
    with log.open("ab") as out:
        try:
            code = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                  stdout=out, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            raise Refused(f"{command[0]} exceeded {timeout} s")
    if code:
        raise Refused(f"{command[0]} failed. See {log.name}")


def inspect(work, env, log, reads, top, timeout):
    """Elaborate the source and check ports, latches and combinational loops."""
    # The vendor macros are read as black boxes so hierarchy -check can resolve them.
    script = (f"read_verilog -lib +/quicklogic/pp3/cells_sim.v "
              f"{env['F4PGA_INSTALL_DIR']}/eos-s3/share/f4pga/techmaps/pp3/cells_sim.v; "
              f"{'; '.join(reads)}; hierarchy -check -top {top}; proc; flatten; "
              f"write_json ports.json; scc -expect 0")
    try:
        run(["yosys", "-q", "-p", script], work, env, log, timeout)
    except Refused as error:
        if (work / "ports.json").is_file():
            raise Refused("The design contains a combinational feedback loop (SCC)")
        raise error
    module = json.loads((work / "ports.json").read_text())["modules"][top]
    ports, vectors = {}, {}
    for name, port in module["ports"].items():
        width = len(port["bits"])
        vectors[name] = (port["direction"], width, port.get("offset", 0))
        single = width == 1 and not port.get("offset")
        for i in range(width):
            ports[name if single else f"{name}[{i + port.get('offset', 0)}]"] = port["direction"]
    latches = sorted(name for name, cell in module["cells"].items()
                     if cell["type"] in LATCH_CELLS)
    if latches:
        raise Refused("Latches are refused because the EOS S3 mapping lowers them to "
                      f"combinational feedback loops: {', '.join(latches[:5])}")
    inits = sorted(name for name, net in module["netnames"].items()
                   if any(ch in "01" for ch in str(net["attributes"].get("init", ""))))
    return ports, vectors, inits


def parse_hold_slack(report_path):
    """Return the worst hold slack in ns from report_timing.hold.rpt, or None."""
    if not report_path.is_file():
        return None
    slacks = [float(m[1]) for m in re.finditer(
        r"^slack\s+\((?:MET|VIOLATED)\)\s+([+-]?\d+(?:\.\d+)?)",
        report_path.read_text(errors="replace"), flags=re.M)]
    return min(slacks) if slacks else None


def features(path):
    """Set bits named by a FASM file, with multi-bit values expanded."""
    found = set()
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].split("{", 1)[0].strip()
        if not line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip()
        ranged = re.fullmatch(r"(.+)\[(\d+)(?::(\d+))?\]", name)
        low = int(ranged[3] or ranged[2]) if ranged else 0
        base = ranged[1] if ranged else name
        if not value:
            found.add(name if ranged else base)
            continue
        number = re.fullmatch(r"\d*'([bhd])([0-9a-fA-F_]+)", value)
        bits = int(number[2].replace("_", ""), {"b": 2, "h": 16, "d": 10}[number[1]]) \
            if number else int(value)
        for i in range(bits.bit_length()):
            if bits >> i & 1:
                found.add(f"{base}[{low + i}]" if ranged else base)
    return found


def ram_mem_features(path):
    """Expand an exported ram.mem file back into X<x>Y<y>.RAM.RAM.INIT[bit] features."""
    found = set()
    words = 0
    if not path.is_file():
        return found, 0
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        addr_s, val_s = line.split(":")
        addr, val = int(addr_s, 16), int(val_s, 16)
        words += 1
        tile = None
        for tname, base in RAM_MEM_BASE.items():
            if base <= addr < base + 1024 * 4 and (addr - base) % 4 == 0:
                tile = tname
                idx = (addr - base) // 4
                break
        if tile is None:
            raise Refused(f"Unexpected address 0x{addr:08x} in ram.mem")
        for b in range(18):
            if (val >> b) & 1:
                found.add(f"{tile}.RAM.RAM.INIT[{idx * 18 + b}]")
    return found, words


def legal_verilog(text, top, vectors):
    """Give the decoded netlist the source's module name and port list.

    The upstream decoder groups some vector ports properly. For others it
    declares each bit as its own port called q[0], which is not legal Verilog.
    Escape those names and wrap them.
    A port the image does not use is left open. Returns the text and those ports.
    """
    header = re.search(r"^module top\s*\((.*?)\);", text, flags=re.M | re.S)
    if not header:
        raise Refused("Unexpected decoder output")
    present = {item.split()[-1] for item in header[1].split(",") if item.strip()}
    grouped = {m[3]: (int(m[1]), int(m[2]))
               for m in re.finditer(r"\[(\d+):(\d+)\]\s*([\w$]+)", header[1])}
    ports, links, absent = [], [], []
    for name, (direction, width, offset) in vectors.items():
        if width == 1 and not offset:
            ports.append(f"{direction} {name}")
            if name in present:
                links.append(f".{name}({name})")
            else:
                absent.append(name)
            continue
        ports.append(f"{direction} [{offset + width - 1}:{offset}] {name}")
        if name in grouped:
            high, low = grouped[name]
            links.append(f".{name}({name}[{high}:{low}])")
            absent += [f"{name}[{i}]" for i in range(offset, offset + width)
                       if not low <= i <= high]
            continue
        text = re.sub(rf"(?<![\w\\$]){re.escape(name)}\[(\d+)\]", rf"\\{name}[\1] ", text)
        for i in range(offset, offset + width):
            if f"{name}[{i}]" in present:
                links.append(f".\\{name}[{i}] ({name}[{i}])")
            else:
                absent.append(f"{name}[{i}]")
    text = re.sub(r"^module top\b", f"module {top}_decoded", text, count=1, flags=re.M)
    joined = ",\n  "
    return (f"{text.rstrip()}\n\nmodule {top} (\n  {joined.join(ports)});\n"
            f"  {top}_decoded image (\n  {joined.join(links)});\nendmodule\n"), absent


def build(args, out):
    root = args.toolchain.expanduser().resolve()
    check_toolchain(root)
    package = PARTS.get(args.part)
    if not package:
        raise Refused(f"Unknown part {args.part}. Known: {', '.join(sorted(PARTS))}")
    if not NAME.fullmatch(args.top):
        raise Refused("--top must be a plain Verilog module name")
    if args.seeds < 1 or args.seeds > 8:
        raise Refused("--seeds must be between 1 and 8")
    clocks = [read_clock(text) for text in args.clock]
    if len({name for name, _ in clocks}) != len(clocks):
        raise Refused("A clock is given twice")
    for path in [args.pcf, *args.extra, *args.sources]:
        if not path.is_file():
            raise Refused(f"{path} does not exist")
    pins, alias = read_pins(root, package)
    nets = read_pcf(args.pcf, pins, alias, package)
    env = toolchain_env(root)
    arch_dir = root / "inst/eos-s3/share/f4pga/arch/ql-eos-s3_wlcsp"
    techmap_dir = root / "inst/eos-s3/share/f4pga/techmaps/pp3"
    arch_xml = arch_dir / "arch_ql-eos-s3_wlcsp.xml"
    rr_graph = arch_dir / "rr_graph_ql-eos-s3_wlcsp.rr_graph.real.bin"
    lookahead = arch_dir / "rr_graph_ql-eos-s3_wlcsp.lookahead.bin"
    place_delay = arch_dir / "rr_graph_ql-eos-s3_wlcsp.place_delay.bin"
    pinmap = arch_dir / f"pinmap_{package}.csv"
    clkmap = arch_dir / f"clkmap_{package}.csv"
    phy_db = arch_dir / "db_phy.pickle"
    lh = lock_hash()
    cache_primary = root / "ql732b.fast.pickle"
    cache_fallback = Path.home() / f".cache/logicrook/ql732b-{lh[:12]}.fast.pickle"

    # Upstream splits paths on spaces, so it works on renamed copies in /tmp.
    with tempfile.TemporaryDirectory(prefix="ql-") as temporary:
        work, log = Path(temporary), out / "build.log"
        tools_log = out / "tools.log"
        folder = work / "build"
        folder.mkdir()
        sources = []
        for i, path in enumerate(args.sources):
            if path.suffix not in (".v", ".sv"):
                raise Refused(f"{path.name}: only .v and .sv sources are accepted")
            sources.append(f"s{i}{path.suffix}")
            shutil.copyfile(path, work / sources[-1])
        for path in args.extra:  # $readmemh and `include files, found by base name.
            if not re.fullmatch(r"[\w.-]+", path.name) or (work / path.name).exists():
                raise Refused(f"--extra {path.name}: unusable or duplicate name")
            shutil.copyfile(path, work / path.name)
            shutil.copyfile(path, folder / path.name)

        reads = [f"read_verilog {name}" for name in sources]
        try:
            reads = open_tristate.resolve("yosys", work, reads, args.top, bidirectional=True, env=env)
        except ValueError as error:
            raise Refused(str(error)) from error
        ports, vectors, inits = inspect(work, env, log, reads, args.top, args.timeout)
        problems = [f"port {p} has no pin" for p in sorted(ports.keys() - nets.keys())]
        problems += [f"{n} is not a port bit" for n in sorted(nets.keys() - ports.keys())]
        for name, _ in clocks:
            if name in ports and name in nets and "CLOCK" not in pins[nets[name]]:
                problems.append(f"clock {name} is on {nets[name]}, which is not a clock pin")
        if problems:
            raise Refused("; ".join(problems))

        pcf_file = work / "pins.pcf"
        sdc_in = work / "clocks.sdc"
        pcf_file.write_text("".join(f"set_io {n} {p}\n" for n, p in nets.items()))
        sdc_in.write_text(
            "".join(f"create_clock -period {1000 / mhz:.6f} {name}\n" for name, mhz in clocks))

        top = args.top
        eblif = folder / f"{top}.eblif"
        sdc_out = folder / f"{top}.sdc"

        # 1. Streamlined Yosys synthesis (emulating init=1 via NOT-gate push-back,
        #    inverting negedge BRAM clocks in fabric, and loading ram_map.v only when needed).
        tcl_file = work / "fast_synth.tcl"
        ram_fix_py = work / "ram_fix.py"
        post_synth_py = work / "post_synth.py"
        tcl_file.write_text(FAST_SYNTH_TCL)
        ram_fix_py.write_text(RAM_FIX_SCRIPT)
        post_synth_py.write_text(POST_SYNTH_SCRIPT)
        synth_env = dict(
            env,
            TECHMAP_PATH=str(techmap_dir),
            DEVICE_CELLS_SIM=str(arch_dir / "cells/ram_sim.v"),
            DEVICE_CELLS_MAP=str(arch_dir / "cells/ram_map.v"),
            TOP=top,
            PCF_FILE=str(pcf_file),
            PINMAP_FILE=str(pinmap),
            OUT_SYNTH_V=f"{top}_synth.v",
            OUT_JSON=f"{top}.json",
            SYNTH_JSON=f"{top}_io.json",
            OUT_EBLIF=f"{top}.eblif",
            OUT_FASM_EXTRA=f"{top}_fasm_extra.fasm",
            USE_ROI="FALSE",
            PYTHON3=f"{root}/env/bin/python",
            RAM_FIX_SCRIPT=str(ram_fix_py),
            POST_SYNTH_SCRIPT=str(post_synth_py),
        )
        # Synthesis runs in a folder of its own.
        read_cmds = "; ".join(f"{command} {work / name}" for command, name in map(str.split, reads))
        try:
            run(["yosys", "-q", "-p", f"{read_cmds}; tcl {tcl_file}"],
                folder, synth_env, tools_log, args.timeout)
        except Refused as err:
            tlog = tools_log.read_text(errors="replace")
            m = re.search(r"RAM_POLARITY_REFUSED:(\w+)", tlog)
            if m:
                raise Refused(
                    f"BRAM uses unsupported inverted/dynamic polarity on {m.group(1)}, "
                    "which upstream EOS S3 ram_map.v drops."
                )
            raise err
        ram_clocks_inverted = (folder / "post_ram.json").is_file()

        # 2. SDC constraint translation.
        run(["python3", "-m", "f4pga.utils.quicklogic.process_sdc_constraints",
             "--sdc-in", str(sdc_in), "--sdc-out", str(sdc_out),
             "--pcf", str(pcf_file), "--eblif", str(eblif)],
            folder, env, log, args.timeout)

        vpr_common = [
            str(arch_xml), f"{top}.eblif", *VPR_BASE_ARGS,
            "--suppress_warnings", f"/dev/null,{VPR_SUPPRESSED_WARNINGS}",
            "--sdc_file", str(sdc_out),
        ]

        # 3. Pack (does not need the 248 MB routing resource graph).
        run(["vpr", *vpr_common, "--pack", "--write_block_usage", "block_usage.json"],
            folder, env, tools_log, args.timeout)
        blocks = json.loads((folder / "block_usage.json").read_text())["blocks"]

        # 4. IO/clock placement constraints and IOMUX configs in one process.
        run(["python3", "-c", CONSTRAINTS_STAGE, top, str(pcf_file), str(pinmap), str(clkmap)],
            folder, env, log, args.timeout)

        # 5. Place + route + analysis across parallel seeds (for clocked designs).
        num_seeds = args.seeds if clocks else 1

        def run_vpr_seed(seed):
            sdir = folder if num_seeds == 1 else (folder / f"seed_{seed}")
            if num_seeds > 1:
                sdir.mkdir()
                for fn in (f"{top}.eblif", f"{top}.net", f"{top}.sdc", f"{top}_constraints.place"):
                    shutil.copyfile(folder / fn, sdir / fn)
            slog = tools_log if num_seeds == 1 else (sdir / "vpr.log")
            cmd = [
                "vpr", *vpr_common,
                "--read_rr_graph", str(rr_graph),
                "--read_router_lookahead", str(lookahead),
                "--read_placement_delay_lookup", str(place_delay),
                "--fix_clusters", f"{top}_constraints.place",
                "--inner_num", "2", "--seed", str(seed),
                "--place", "--route", "--analysis",
                "--write_timing_summary", "timing_summary.json",
            ]
            try:
                run(cmd, sdir, env, slog, args.timeout)
            except Refused as err:
                return seed, sdir, slog, None, None, False, str(err)
            text = slog.read_text(errors="replace")
            if "Circuit successfully routed" not in text:
                return seed, sdir, slog, None, None, False, "The router did not report success"
            ts = json.loads((sdir / "timing_summary.json").read_text())
            hslack = parse_hold_slack(sdir / "report_timing.hold.rpt") if clocks else None
            met = (ts["swns"] >= 0 and (hslack is None or hslack >= 0)) if clocks else True
            return seed, sdir, slog, ts, hslack, met, None

        if num_seeds == 1:
            seed_results = [run_vpr_seed(1)]
        else:
            with ThreadPoolExecutor(max_workers=num_seeds) as pool:
                seed_results = list(pool.map(run_vpr_seed, range(1, num_seeds + 1)))

        ok_seeds = [r for r in seed_results if r[3] is not None]
        if not ok_seeds:
            if num_seeds > 1:
                with tools_log.open("ab") as dst:
                    dst.write(seed_results[0][2].read_bytes())
            raise Refused(seed_results[0][6] or "The router did not report success")

        # Prefer timing-met runs with highest estimated fmax; else best fmax.
        best = max(ok_seeds, key=lambda r: (1 if r[5] else 0, r[3].get("fmax") or 0.0, -r[0]))
        best_seed, best_dir, best_log, timing, hold_slack, best_met, _ = best
        if num_seeds > 1:
            with tools_log.open("ab") as dst:
                dst.write(f"\n=== Selected VPR seed {best_seed} of {num_seeds} ===\n".encode())
                dst.write(best_log.read_bytes())
            for fn in (f"{top}.place", f"{top}.route", "timing_summary.json",
                       "report_timing.setup.rpt", "report_timing.hold.rpt"):
                if (best_dir / fn).is_file():
                    shutil.copyfile(best_dir / fn, folder / fn)

        detail = tools_log.read_text(errors="replace")
        counts = {int(n) for n in re.findall(r"Netlist contains (\d+) clocks", detail)}
        if counts != {len(clocks)}:
            raise Refused(f"The netlist has {sorted(counts)} clocks but {len(clocks)} "
                          "were constrained")

        for name in ("report_timing.setup.rpt", "report_timing.hold.rpt"):
            shutil.copyfile(folder / name, out / name)
        setup_met = timing["swns"] >= 0 if clocks else None
        hold_met = (hold_slack is None or hold_slack >= 0) if clocks else None
        timing_met = (setup_met and hold_met) if clocks else None

        if clocks and not timing_met:
            result = {
                "part": args.part, "package": package, "top": top,
                "clocks_mhz": dict(clocks), "pins": nets, "blocks": blocks,
                "estimated_fmax_mhz": timing["fmax"],
                "worst_setup_slack_ns": timing["swns"],
                "worst_hold_slack_ns": hold_slack,
                "timing_met": False,
                "vpr_seed": best_seed,
                "vpr_seeds_tried": num_seeds,
                "fasm_features_read_back": 0,
                "undecoded_blocks": {},
                "toolchain_lock_sha256": lh,
                "exported": False,
            }
            (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
            reason = (f"worst setup slack {timing['swns']} ns" if not setup_met
                      else f"worst hold slack {hold_slack} ns")
            print(f"Timing not met: {reason}. No image exported.")
            return 3

        # 6. Emit FASM from the routed circuit.
        run(["genfasm", *vpr_common, "--read_rr_graph", str(rr_graph)],
            folder, env, tools_log, args.timeout)
        fasm_extra = folder / f"{top}_fasm_extra.fasm"
        if fasm_extra.is_file():
            with (folder / f"{top}.fasm").open("a") as dst:
                dst.write(fasm_extra.read_text())

        routed = features(folder / f"{top}.fasm")
        routed_ram_init = {f for f in routed if ".RAM.RAM.INIT" in f}
        routed_bit = routed - routed_ram_init

        # 7. Fast single-process bitstream assembly, readback check, decode and exports.
        try:
            run(["python3", "-c", BITSTREAM_STAGE, top, package, str(pcf_file),
                 str(pinmap), str(phy_db), str(cache_primary), str(cache_fallback)],
                folder, env, log, args.timeout)
        except Refused as error:
            if "READBACK_MISMATCH" in log.read_text(errors="replace"):
                raise Refused("The image does not survive disassembly and reassembly")
            raise error

        if (folder / f"{top}.bit").stat().st_size != IMAGE_BYTES:
            raise Refused("Unexpected image size")

        # Read back disassembled features directly (each line in readback.fasm is a single active signature).
        readback_set = {line.strip() for line in (folder / "readback.fasm").read_text().splitlines() if line.strip()}
        missing = routed_bit - readback_set
        if missing or not routed_bit:
            raise Refused(f"{len(missing)} routed features are absent from the image, "
                          f"for example {sorted(missing)[:3]}")
        ram_mem = folder / "ram.mem"
        ram_readback, ram_init_words = ram_mem_features(ram_mem)
        if ram_readback != routed_ram_init:
            diff = routed_ram_init ^ ram_readback
            raise Refused(f"{len(diff)} RAM.RAM.INIT bits mismatch ram.mem readback, "
                          f"for example {sorted(diff)[:3]}")
        checked = len(routed_bit) + len(ram_readback)

        raw_decoded = (folder / f"{top}.bit.v").read_text()
        decoded_rams = len(re.findall(r"\bram8k_2x1_cell_macro\b", raw_decoded))
        decoded_mults = len(re.findall(r"\bqlal4s3_mult_cell_macro\b", raw_decoded))
        undecoded = {}
        if blocks.get("PB-RAM", 0) > decoded_rams:
            undecoded["RAM"] = blocks["PB-RAM"] - decoded_rams
        if blocks.get("PB-MULT", 0) > decoded_mults:
            undecoded["MULT"] = blocks["PB-MULT"] - decoded_mults
        if undecoded and not args.allow_undecoded_blocks:
            raise Refused(f"The design has undecoded blocks {undecoded}, so the result "
                          "cannot be checked. --allow-undecoded-blocks overrides this.")

        exports = {f"{top}.bit": f"{top}.bit", f"{top}.bin": f"{top}.bin",
                   f"{top}.jlink": f"{top}.jlink", f"{top}.openocd": f"{top}.openocd",
                   f"{top}_bit.h": f"{top}_bit.h", f"{top}.fasm": f"{top}.fasm",
                   f"{top}_iomux.jlink": f"{top}_iomux.jlink",
                   f"{top}_iomux.openocd": f"{top}_iomux.openocd",
                   f"{top}_iomux.bin": f"{top}_iomux.bin"}
        for source in exports:
            if not (folder / source).is_file() or not (folder / source).stat().st_size:
                raise Refused(f"Missing output {source}")

        decoded, absent = legal_verilog(raw_decoded, top, vectors)
        absent_outputs = [p for p in absent if ports.get(p) != "input"]
        if absent_outputs and not args.allow_undecoded_blocks:
            raise Refused(
                f"Output/inout port(s) missing from decoded image: {', '.join(absent_outputs[:5])}"
            )

        for source, name in exports.items():
            shutil.copyfile(folder / source, out / name)
        ram_init_file = None
        if ram_init_words > 0:
            ram_init_file = f"{top}_ram.mem"
            shutil.copyfile(ram_mem, out / ram_init_file)
        (out / f"{top}.decoded.v").write_text(decoded)
        sha256_map = {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
                      for name in (f"{top}.bit", f"{top}.bin")}
        if ram_init_file:
            sha256_map[ram_init_file] = hashlib.sha256((out / ram_init_file).read_bytes()).hexdigest()
        result = {
            "part": args.part, "package": package, "top": top,
            "clocks_mhz": dict(clocks), "pins": nets, "blocks": blocks,
            "estimated_fmax_mhz": timing["fmax"] if clocks else None,
            "worst_setup_slack_ns": timing["swns"] if clocks else None,
            "worst_hold_slack_ns": hold_slack,
            "timing_met": timing_met,
            "vpr_seed": best_seed,
            "vpr_seeds_tried": num_seeds,
            "fasm_features_read_back": checked,
            "undecoded_blocks": undecoded,
            "initialized_registers": inits,
            "ram_clocks_inverted_in_fabric": ram_clocks_inverted,
            "ram_init_file": ram_init_file,
            "ram_init_words": ram_init_words,
            "ram_init_note": (
                f"Block RAM initialization contents are not stored in {top}.bit; "
                f"load {ram_init_file} from Cortex-M4 firmware into the memory-mapped "
                "eFPGA RAM window (0x40018000-0x4001bfff) after configuring the fabric."
            ) if ram_init_file else None,
            "toolchain_lock_sha256": lh,
            "ports_unused_by_image": absent,
            "exported": True,
            "sha256": sha256_map,
        }
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        speed = f", estimated {timing['fmax']:.1f} MHz" if clocks else ""
        ram_msg = f", RAM init in {ram_init_file} ({ram_init_words} words, load via M4)" if ram_init_file else ""
        print(f"Exported {out / (top + '.bit')}{speed}{ram_msg}")
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--toolchain", type=Path, required=True, help="setup_quicklogic.py prefix")
    parser.add_argument("--part", required=True, help="EOS-S3-PU64, EOS3FF512-PDN64, ...")
    parser.add_argument("--top", required=True)
    parser.add_argument("--pcf", type=Path, required=True, help="one 'set_io <port> <pin>' per line")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--clock", action="append", default=[], metavar="NAME=MHZ",
                       help="clock port or internal clock net; repeat for each clock")
    group.add_argument("--no-clock", action="store_true", help="the design has no clock")
    parser.add_argument("--out", type=Path, required=True, help="new or empty directory")
    parser.add_argument("--extra", type=Path, action="append", default=[],
                        help="`include or $readmem file, found by base name")
    parser.add_argument("--seeds", type=int, default=2,
                        help="parallel VPR placement seeds for clocked designs (default: 2)")
    parser.add_argument("--allow-undecoded-blocks", action="store_true",
                        help="export designs with undecoded blocks, which cannot be checked")
    parser.add_argument("--timeout", type=int, default=600, help="seconds for each tool run")
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SystemExit(f"{out} is not empty")
    out.mkdir(parents=True, exist_ok=True)
    try:
        return build(args, out)
    except Refused as error:
        print(f"Refused: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env bash
# check_machxo.sh <design dir> <design.bit> [work dir]   functional check for FAMILY=machxo2 (MachXO2, XO3, XO3D), the
# counterpart of the ECP5 branch of check.sh: the same stimulus on the RTL and on the routed bitstream; every output
# bit the RTL knows must be equal every cycle, and z must be z (trace_cmp_machxo.py). Two runs: reset once at the start, and reset pulsed
# periodically (a lost reset looks like a working one otherwise). The .bit is decompiled by tools/machxo_vlog.py and wrapped
# in the RTL's ports (machxo_wrap.py, pad data and output enable); slices, block RAM, IO registers from tools/machxo_slice_sim.v,
# machxo_ebr_sim.v, oscillator, PLL, DDR from lib/machxo/prims_sim.v. Block RAM and PLL settings come from the text configuration next to
# the bitstream, which must pack to exactly the bitstream. TB in design.cfg as in check.sh, otherwise generated from the top's ports (gen_tb_machxo.py).
# Prints "CHECK PASS (...)" or "CHECK FAIL: ...", exit status 0 or 1. Blocks without a model are refused. Limits: results/machxo-coverage.md.
set -euo pipefail
ulimit -c 0	# ecppack aborts on settings it cannot set: no crash dumps
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; A="$(realpath "$2")"; W="$(realpath -ms "${3:-$(dirname "$2")/check}")"
TB=""; read_design_cfg "$D" TOP DEVICE PACKAGE SRCS
source "$ROOT/scripts/gate_replay.sh"
prepare_replay
rm -rf "$W"; mkdir -p "$W/rtl" "$W/gate" "$W/rtl2" "$W/gate2"; cd "$W"
YOSYS="${YOSYS_MACHXO:-$YOSYS_LATTICE}"
SHARE="$(dirname "$(readlink -f "$YOSYS")")/../share/yosys"
YF="${YFAM:-xo2}"
# Yosys' library: LUT4, CCU2D, PFUMX, L6MUX21, TRELLIS_FF and its .vh includes
CELLS="$SHARE/lattice/cells_sim_$YF.v"; INC=(-I"$SHARE/lattice" -DNO_INCLUDES)
PRIMS="$ROOT/lib/machxo/prims_sim.v"
FWTMP="$(mktemp -d)"; trap 'rm -rf "$FWTMP"' EXIT
FWI="$(fw_inc "$FWTMP")"
# first, before anything reads the RTL: the bitstream must belong to its configuration, and a block without a model is refused
CFG="${A%.bit}.config"; uc=$(sed -n 's/^\.sysconfig USERCODE \(0x[0-9A-Fa-f]*\).*/\1/p' "$CFG" | head -1)
# CONFIG_SECURE=ON: build.sh adds the security command after ecppack (tools/machxo_jed.py --secure); the repack gets it too
sec() { if grep -q '^\.sysconfig CONFIG_SECURE ON' "$CFG"; then python3 "$ROOT/tools/machxo_jed.py" --secure gate/repack.bit > /dev/null; fi; }
# try compressed first unless COMPRESS_CONFIG OFF (matches build.sh default, avoids double ecppack)
z1=--compress; z2=""
if grep -q '^\.sysconfig COMPRESS_CONFIG OFF' "$CFG"; then z1=""; z2=--compress; fi
"$ECPPACK" $z1 ${uc:+--usercode $((uc))} "$CFG" gate/repack.bit; sec
cmp -s gate/repack.bit "$A" || { "$ECPPACK" $z2 ${uc:+--usercode $((uc))} "$CFG" gate/repack.bit; sec; cmp -s gate/repack.bit "$A"; } || 	{ echo "CHECK FAIL: $CFG does not pack to $A"; exit 1; }	# packed plain or compressed (scripts/build.sh compresses MachXO2/3)
python3 "$ROOT/tools/machxo_vlog.py" --config "$CFG" --hard gate/hard.v --names gate/names.json --package "$PACKAGE" --lpf "$D/pins.lpf" \
	-n gate_raw "$A" > gate/raw.v 2> gate/vlog.log || { echo "CHECK FAIL: $(tail -1 gate/vlog.log)"; exit 1; }
sha256sum "$A" "$CFG" "$D/pins.lpf" "$W/gate/"{raw.v,hard.v,names.json} > gate/vlog.tmp 2>/dev/null \
	&& mv gate/vlog.tmp gate/vlog.sha256 || true
(cd "$D" && "$YOSYS" -q -p "read_verilog -lib \"$ROOT/lib/machxo/prims_bb.v\"; read_verilog $FWI $SRCS; hierarchy -top $TOP; proc; ${YOSYS_PRE:-} write_json $FWTMP/ports.json") > /dev/null
mv "$FWTMP/ports.json" ports.json
gen() {	# tb.v of one run: no pulses, or pulses
	local pulse="$1" out="$2"
	if [ -n "$TB" ]; then
		cp "$ROOT/$TB" "$out"
		[ "$pulse" = 0 ] || sed -i "s/if (cyc == 10) resetn <= 1;/resetn <= !(cyc < 10 || cyc % $pulse < 3);/" "$out"
	else
		FPGAFLOW_RECORD_INPUTS="$replay" CHECK_PULSE="$pulse" CHECK_IGNORE="${CHECK_IGNORE:-}" CHECK_RST="${CHECK_RST:-}" python3 "$ROOT/scripts/gen_tb_machxo.py" ports.json "$TOP" "$CLK" > "$out"
	fi
}
P=(); if [ -n "$TB" ]; then N=$(python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["modules"][sys.argv[2]]["ports"]; print(len(p["dout"]["bits"]) if "dout" in p else 0)' ports.json "$TOP" 2>/dev/null || echo 0); P=(-Ptb.N=$N); fi
gen 0 tb.v; gen "${CHECK_PULSE_PERIOD:-1000}" tb2.v
# the EBR defparams into module gate_raw (before its endmodule)
awk -v f=gate/hard.v '/^module gate_raw\(/ {in_g=1} in_g && /^endmodule/ {while ((getline l < f) > 0) print l; in_g=0} 1' gate/raw.v > gate/gate_raw.v
python3 "$ROOT/scripts/machxo_wrap.py" ports.json "$TOP" gate/gate_raw.v > gate/gate.v 2> gate/wrap.err || { echo "CHECK FAIL: $(tail -1 gate/wrap.err)"; exit 1; }
# Run both RTL and bitstream simulations for both testbenches (no-pulse + reset-pulse) in parallel
run_rtl() { ( cd "$1" && iverilog -g2012 -I"$ROOT/lib/fw" "${INC[@]}" "${P[@]}" -o sim "${SRC_PATHS[@]}" -l "$PRIMS" -l "$ROOT/tools/machxo_ebr_sim.v" -l "$CELLS" -l "$SHARE/lattice/cells_ff.vh" -l "$SHARE/lattice/cells_io.vh" "$W/$2" 2> iverilog.log && vvp -n sim > sim.log ); }
run_gate() { ( cd "$1" && iverilog -g2012 "${INC[@]}" "${P[@]}" -o sim "$W/gate/gate_raw.v" "$W/gate/gate.v" "$ROOT/tools/machxo_slice_sim.v" "$ROOT/tools/machxo_ebr_sim.v" -l "$PRIMS" "$CELLS" "$W/$2" 2> iverilog.log && vvp -n sim "${guard[@]}" > sim.log ); }
run_rtl rtl tb.v & p1=$!
run_gate gate tb.v & p2=$!
run_rtl rtl2 tb2.v & p3=$!
run_gate gate2 tb2.v & p4=$!
wait "$p1" || { echo "CHECK FAIL: RTL simulation: $(tail -1 rtl/iverilog.log)"; exit 1; }
wait "$p2" || { echo "CHECK FAIL: bitstream simulation: $(tail -1 gate/iverilog.log)"; exit 1; }
wait "$p3" || { echo "CHECK FAIL: RTL simulation: $(tail -1 rtl2/iverilog.log)"; exit 1; }
wait "$p4" || { echo "CHECK FAIL: bitstream simulation: $(tail -1 gate2/iverilog.log)"; exit 1; }
if ! try_replay machxo2 "$YOSYS" 20000 "$CELLS"; then
	( cd gate && vvp -n sim > sim.log ) & p2=$!
	( cd gate2 && vvp -n sim > sim.log ) & p4=$!
	wait "$p2" || { echo "CHECK FAIL: bitstream simulation: $(tail -1 gate/sim.log)"; exit 1; }
	wait "$p4" || { echo "CHECK FAIL: bitstream simulation: $(tail -1 gate2/sim.log)"; exit 1; }
fi
r1=$(python3 "$ROOT/scripts/trace_cmp_machxo.py" rtl/trace.txt gate/trace.txt "") || { echo "$r1"; exit 1; }
r2=$(python3 "$ROOT/scripts/trace_cmp_machxo.py" rtl2/trace.txt gate2/trace.txt "reset pulses") || { echo "$r2"; exit 1; }
echo "${r1%)}; ${r2#CHECK PASS (})"

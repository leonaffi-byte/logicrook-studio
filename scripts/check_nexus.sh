#!/usr/bin/env bash
# check_nexus.sh <design dir> <design.bit> [work dir]   functional check for FAMILY=nexus (CrossLink-NX, Certus-NX), the counterpart of check_machxo.sh:
# the same stimulus on the RTL and on the routed bitstream; every output bit the RTL knows must be equal every cycle (trace_cmp.py). The .bit is unpacked by
# prjoxide and decompiled by tools/nexus_vlog.py using the Oxide database, then wrapped in the RTL's ports (ecp5_wrap.py). Cells: tools/nexus_{slice,ebr,dsp}_sim.v, clock gates lib/nexus/hard_sim.v (both sides).
# TB in design.cfg as in check.sh, otherwise generated from the top's ports. Prints "CHECK PASS (...)" or "CHECK FAIL: ...", exit status 0 or 1. Blocks without a
# model, and settings not on the decompiler's lists are refused, also exit 1. Limits and inherited assumptions: results/nexus-coverage.md.
set -euo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; A="$(realpath "$2")"; W="$(realpath -ms "${3:-$(dirname "$2")/check}")"
TB=""; CHECK_IGNORE=""; CHECK_RST=""; read_design_cfg "$D" TOP DEVICE PACKAGE SRCS
source "$ROOT/scripts/gate_replay.sh"
prepare_replay
rm -rf "$W"; mkdir -p "$W/rtl" "$W/gate"; cd "$W"
YC="${YOSYS_NEXUS:-$YOSYS_LATTICE}"
OXDB="${OXIDE_DB:-$OXIDE/database/LIFCL}"
FWTMP="$(mktemp -d)"; trap 'rm -rf "$FWTMP"' EXIT
FWI="$(fw_inc "$FWTMP")"
python3 "$ROOT/tools/nexus_vlog.py" --db "$OXDB" --pdc "$D/pins.pdc" --package "$PACKAGE" --prjoxide "$PRJOXIDE" --work gate --stats gate/stats.json -n gate_raw "$A" > gate/gate_raw.v 2> gate/vlog.log \
	|| { echo "CHECK FAIL: $(tail -1 gate/vlog.log)"; exit 1; }
( shopt -s nullglob
  sha256sum "$A" "$D/pins.pdc" "$W/gate/gate_raw.v" "$W/gate/"*.mem > gate/vlog.tmp 2>/dev/null \
	&& mv gate/vlog.tmp gate/vlog.sha256 ) || true
(cd "$D" && "$YC" -q -p "read_verilog $FWI $SRCS; hierarchy -top $TOP; proc; ${YOSYS_PRE:-} write_json $FWTMP/ports.json") > /dev/null
mv "$FWTMP/ports.json" ports.json
if [ -n "$TB" ]; then
	cp "$ROOT/$TB" tb.v
	N=$(python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["modules"][sys.argv[2]]["ports"]; print(len(p["dout"]["bits"]) if "dout" in p else 0)' ports.json "$TOP" 2>/dev/null || echo 0)
	P=(-Ptb.N=$N)
else
	FPGAFLOW_RECORD_INPUTS="$replay" CHECK_IGNORE="${CHECK_IGNORE:-}" CHECK_RST="${CHECK_RST:-}" CHECK_RST_EVERY="${CHECK_RST_EVERY:-1009}" python3 "$ROOT/scripts/gen_tb.py" ports.json "$TOP" "$CLK" > tb.v; P=()
fi
python3 "$ROOT/scripts/ecp5_wrap.py" ports.json "$TOP" gate/gate_raw.v "$CLK" > gate/gate.v 2> gate/wrap.err || { echo "CHECK FAIL: $(tail -1 gate/wrap.err | cut -c1-150)"; exit 1; }
use_v=0
if [ "${SIM:-auto}" = verilator ]; then use_v=1
elif [ "${SIM:-auto}" = auto ] && command -v verilator >/dev/null 2>&1 && [ "$(wc -l < gate/gate_raw.v)" -gt 15000 ] && ! grep -qE 'weak1|weak0|\bBB\b|\bOBZ\b' tb.v gate/gate_raw.v; then use_v=1; fi
if [ "$use_v" = 1 ]; then
	gflag=(); [ -n "${N:-}" ] && gflag=(-GN="$N")
	( cd rtl && rm -rf obj_v trace.txt && verilator --binary --timing -j 0 --top-module tb --Mdir obj_v -o sim_v --Wno-fatal --Wno-lint --Wno-style --Wno-ASSIGNIN --Wno-TIMESCALEMOD --Wno-INITIALDLY --Wno-DEFPARAM --Wno-BLKSEQ --Wno-MULTIDRIVEN --Wno-UNOPTFLAT --Wno-IMPLICIT --Wno-DECLFILENAME "${gflag[@]}" -I"$ROOT/lib/fw" "${SRC_PATHS[@]}" -v "$ROOT/lib/nexus/hard_sim.v" ../tb.v > v_build.log 2>&1 && timeout "${SIM_TMO:-900}" ./obj_v/sim_v > sim.log 2>&1 ) & pid_r=$!
	( cd gate && rm -rf obj_v trace.txt && verilator --binary --timing -j 0 --top-module tb --Mdir obj_v -o sim_v --Wno-fatal --Wno-lint --Wno-style --Wno-ASSIGNIN --Wno-TIMESCALEMOD --Wno-INITIALDLY --Wno-DEFPARAM --Wno-BLKSEQ --Wno-MULTIDRIVEN --Wno-UNOPTFLAT --Wno-IMPLICIT --Wno-DECLFILENAME "${gflag[@]}" gate_raw.v gate.v -v "$ROOT/tools/nexus_slice_sim.v" -v "$ROOT/tools/nexus_ebr_sim.v" -v "$ROOT/tools/nexus_dsp_sim.v" -v "$ROOT/lib/nexus/hard_sim.v" ../tb.v > v_build.log 2>&1 && timeout "${SIM_TMO:-900}" ./obj_v/sim_v > sim.log 2>&1 ) & pid_g=$!
	if wait "$pid_r" && wait "$pid_g" && [ -s rtl/trace.txt ] && [ -s gate/trace.txt ]; then
		if python3 "$ROOT/scripts/trace_cmp.py" rtl/trace.txt gate/trace.txt > trace_cmp.out 2>&1 && grep -q '^CHECK PASS' trace_cmp.out; then
			cat trace_cmp.out; exit 0
		fi
	fi
fi
( cd rtl && iverilog -g2012 -I"$ROOT/lib/fw" "${P[@]}" -o sim "${SRC_PATHS[@]}" -l "$ROOT/lib/nexus/hard_sim.v" ../tb.v && vvp -n sim > sim.log ) & pid_r=$!
run_gate_sim() {
	local s=0
	timeout "${SIM_TMO:-900}" vvp -n sim "$@" > sim.log || s=$?
	[ $s -ne 124 ] || { echo timeout > timeout; s=0; }
	return "$s"
}
( cd gate && iverilog -g2012 "${P[@]}" -o sim gate_raw.v gate.v "$ROOT/tools/nexus_slice_sim.v" "$ROOT/tools/nexus_ebr_sim.v" "$ROOT/tools/nexus_dsp_sim.v" "$ROOT/lib/nexus/hard_sim.v" ../tb.v 2> iverilog.log && run_gate_sim "${guard[@]}" ) & pid_g=$!
wait "$pid_r"
wait "$pid_g"
if [ ! -f gate/timeout ] && ! try_replay nexus "$YC"; then
	( cd gate && run_gate_sim )
fi
# a netlist that never settles (a combinational loop, e.g. an accumulator whose sum feeds itself unregistered) stops the simulator's time: a fail, not a hang
[ -f gate/timeout ] && { rm -f gate/timeout; echo "CHECK FAIL: the bitstream's simulation did not finish in ${SIM_TMO:-900} s (a loop that never settles)"; exit 1; }
python3 "$ROOT/scripts/trace_cmp.py" rtl/trace.txt gate/trace.txt

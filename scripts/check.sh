#!/usr/bin/env bash
# check.sh <design dir> <bitstream> [work dir]   functional check (WSL): the same stimulus on the RTL and on the
# routed bitstream; every output bit the RTL knows must be equal every cycle (trace_cmp.py). Testbench: TB in design.cfg
# (the CPU benchmarks: lib/tb/tb_multi_rv.v, firmware lib/fw), otherwise generated from the top's ports (gen_tb.py:
# pseudo-random inputs). iCE40: <bitstream> is the .asc, decompiled by icebox_vlog, Yosys cell models. ECP5
# (FAMILY=ecp5): the .bit, decompiled by Project Trellis' ecp_vlog (tools/ecp_vlog_run.py) and wrapped in the RTL's
# ports (ecp5_wrap.py), block RAM and multipliers from lib/ecp5/ebr_sim.v, dsp_sim.v, other blocks from lib/ecp5/hard_sim.v (on the RTL side too; stand-ins log their inputs on "HIP" lines, compared
# as a list), pads with their output enables. Prints "CHECK PASS (...)" or "CHECK FAIL: ...".
set -euo pipefail
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; A="$(realpath "$2")"; W="$(realpath -ms "${3:-$(dirname "$2")/check}")"
TB=""; FAMILY=ice40; read_design_cfg "$D" TOP DEVICE PACKAGE SRCS
[ "$FAMILY" = machxo2 ] && exec bash "$ROOT/scripts/check_machxo.sh" "$@"
rm -rf "$W"; mkdir -p "$W/rtl" "$W/gate"; cd "$W"
SHARE="$(dirname "$(readlink -f "$(which "$YOSYS")")")/../share/yosys"
CELLS="$W/cells_sim.v"	# Yosys models; iCE40 PLLs as functional stand-ins (sim_cells.py)
INC=(); HARD=()
if [ "$FAMILY" = ecp5 ]; then cp "$SHARE/ecp5/cells_sim.v" "$CELLS"; INC=(-I"$SHARE/ecp5")	# its .vh includes
	# GSR on the RTL side: Yosys' TRELLIS_FF does not watch it
	python3 - "$CELLS" <<'EOPY'
import sys
p = sys.argv[1]; s = open(p).read()
a = s.index("module TRELLIS_FF("); b = s.index("endmodule", a)
s = s[:b] + 'wire ecp5_gsr_low = GSR == "ENABLED" && ecp5_gsr_net.n === 1\'b0;\nalways @(ecp5_gsr_low) if (ecp5_gsr_low) force Q = REGSET == "SET"; else release Q;\n' + s[b:]
# its write enable in a distributed RAM: an always @(*), which stays x until the input first changes: no write while WRE is constant from time 0 (a real write with WREMUX INV)
import re
s = re.sub(r'reg muxwre;\s*always @\(\*\)\s*case \(WREMUX\).*?endcase', 'wire muxwre = WREMUX == "1" ? 1\'b1 : WREMUX == "0" ? 1\'b0 : WREMUX == "INV" ? ~WRE : WRE;', s, flags=re.S)
open(p, "w").write(s)
EOPY
	HARD=(-DECP5_GSR "$ROOT/lib/ecp5/gsr_net.v" -l "$ROOT/lib/ecp5/hard_sim.v")
else python3 "$ROOT/scripts/sim_cells.py" "$SHARE/ice40/cells_sim.v" > "$CELLS" 2> /dev/null; fi
FWTMP="$(mktemp -d)"; trap 'rm -rf "$FWTMP"' EXIT
FWI="$(fw_inc "$FWTMP")"
SV=""; for s in "${SRC_FILES[@]}"; do case "$s" in *.sv) SV="-sv" ;; esac; done
ports() { (cd "$D" && "$YOSYS" -q -p "read_verilog $SV $FWI $SRCS; hierarchy -top $TOP; proc; ${YOSYS_PRE:-} write_json $FWTMP/ports.json") > /dev/null && mv "$FWTMP/ports.json" ports.json; }
if [ -z "$TB" ] || [ "$FAMILY" = ecp5 ]; then ports; fi	# the RTL's ports: generated testbench, ECP5 wrapper
source "$ROOT/scripts/gate_replay.sh"
prepare_replay "${CHECK_CYCLES:-20000}"
if [ -n "$TB" ]; then
	cp "$ROOT/$TB" tb.v
	if [ -f ports.json ]; then
		N=$(python3 -c 'import json,sys; p=json.load(open(sys.argv[1]))["modules"][sys.argv[2]]["ports"]; print(len(p["dout"]["bits"]) if "dout" in p else 0)' ports.json "$TOP" 2>/dev/null || echo 0)
	else
		N=$( { cat "$D/pins.pcf" 2> /dev/null || grep LOCATE "$D/pins.lpf" 2> /dev/null || true; } | grep -c 'dout' || true)
	fi
	P=(-Ptb.N=$N)
else
	[ "$FAMILY" = ecp5 ] && export CHECK_PADS=1
	FPGAFLOW_RECORD_INPUTS="$replay" CHECK_IGNORE="${CHECK_IGNORE:-}" CHECK_RST="${CHECK_RST:-}" python3 "$ROOT/scripts/gen_tb.py" ports.json "$TOP" "$CLK" ${CHECK_CYCLES:-} > tb.v; P=()
fi
sim_v() {
	# Fast Verilator 5+ compiled simulation (when SIM=verilator or SIM=auto on large non-tristate netlists); falls back to iverilog on any unsupported construct
	local dir="$1" top_n="$2"; shift 2
	command -v verilator >/dev/null 2>&1 || return 1
	local gflag=()
	[ -n "$top_n" ] && gflag=(-GN="$top_n")
	( cd "$dir" && rm -rf obj_v trace.txt && verilator --binary --timing -j 0 --top-module tb --Mdir obj_v -o sim_v \
		--Wno-fatal --Wno-lint --Wno-style --Wno-ASSIGNIN --Wno-TIMESCALEMOD --Wno-INITIALDLY --Wno-DEFPARAM \
		--Wno-BLKSEQ --Wno-MULTIDRIVEN --Wno-UNOPTFLAT --Wno-IMPLICIT --Wno-DECLFILENAME "${gflag[@]}" "$@" > v_build.log 2>&1 \
		&& ./obj_v/sim_v > sim.log 2>&1 )
}
run_rtl_iv() {
	( cd rtl && iverilog -g2012 -I"$ROOT/lib/fw" "${INC[@]}" "${P[@]}" -o sim "${SRC_PATHS[@]}" "${HARD[@]}" ${HARD[@]:+-l "$ROOT/lib/ecp5/prim_sim.v" -l "$ROOT/lib/ecp5/dsp_sim.v"} -l "$CELLS" ../tb.v 2> iverilog.log && vvp -n sim > sim.log )
}
if [ "$FAMILY" = ecp5 ]; then
	prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
	# block RAM settings and contents come from the text configuration next to the bitstream (Trellis cannot decode
	# them from the bitstream): it must pack to exactly this bitstream
	CFG="${A%.bit}.config"; "$ECPPACK" "$CFG" gate/repack.bit
	cmp -s gate/repack.bit "$A" || { echo "CHECK FAIL: $CFG does not pack to $A"; exit 0; }
	python3 "$ROOT/tools/ecp_vlog_run.py" --config "$CFG" --hard gate/hard.v --names gate/names.json --package "$PACKAGE" --lpf "$D/pins.lpf" \
		-n gate_raw "$A" > gate/raw.v 2> gate/ecp_vlog.log || { echo "CHECK FAIL: $(tail -1 gate/ecp_vlog.log)"; exit 0; }
	sha256sum "$A" "$CFG" "$D/pins.lpf" "$W/gate/"{raw.v,hard.v,names.json} > gate/vlog.tmp 2>/dev/null \
		&& mv gate/vlog.tmp gate/vlog.sha256 || true
	# a block with neither a model nor a pad would be open inputs and unobserved outputs
	UNK=$(sed -n '/^module gate_raw(/,/^);/p' gate/raw.v | grep -E 'put wire ' | sed -E 's/.*put wire //; s/[ ,]+$//' | grep -vE '[$](O|I|T|IOLDO|IOLTO)$|DCC[[:alnum:]_]*[$]CLK[IO]$' | tr '\n' ' ' || true)
	[ -z "$UNK" ] || { echo "CHECK FAIL: ports of blocks not modelled: ${UNK:0:200}"; exit 0; }
		# nets with two drivers are left out of the netlist by ecp_vlog: never a silent X
		if grep -q "^Unhandled multi-root" gate/raw.v; then echo "CHECK FAIL: two drivers on a net: $(grep -A1 -m1 '^Unhandled multi-root' gate/raw.v | tail -1 | cut -c1-120)"; exit 0; fi
	# the EBR and multiplier defparams into module gate_raw (before its endmodule)
	awk -v f=gate/hard.v '/^module gate_raw\(/ {in_g=1} in_g && /^endmodule/ {while ((getline l < f) > 0) print l; in_g=0} 1' gate/raw.v > gate/gate_raw.v
	python3 "$ROOT/scripts/ecp5_wrap.py" ports.json "$TOP" gate/gate_raw.v "$CLK" > gate/gate.v 2> gate/wrap.log || { echo "CHECK FAIL: $(tail -1 gate/wrap.log)"; exit 0; }
	use_v=0
	if [ "${SIM:-auto}" = verilator ]; then use_v=1
	elif [ "${SIM:-auto}" = auto ] && [ "$(wc -l < gate/gate_raw.v)" -gt 15000 ] && ! grep -qE 'weak1|weak0|ECP5_HARD_GSR|ECP5_HARD_DTR' tb.v gate/gate_raw.v; then use_v=1; fi
	v_ok=0
	if [ "$use_v" = 1 ]; then
		( sim_v rtl "${N:-}" -I"$ROOT/lib/fw" "${INC[@]}" "${SRC_PATHS[@]}" -v "$ROOT/lib/ecp5/prim_sim.v" -v "$ROOT/lib/ecp5/dsp_sim.v" -v "$ROOT/lib/ecp5/gsr_net.v" -v "$ROOT/lib/ecp5/hard_sim.v" -v "$CELLS" ../tb.v ) & pid_r=$!
		( sim_v gate "${N:-}" "${INC[@]}" gate_raw.v gate.v -v "$ROOT/lib/ecp5/trellis_slice_sim.v" -v "$ROOT/lib/ecp5/ebr_sim.v" -v "$ROOT/lib/ecp5/dsp_sim.v" -v "$ROOT/lib/ecp5/gsr_net.v" -v "$ROOT/lib/ecp5/hard_sim.v" -v "$CELLS" ../tb.v ) & pid_g=$!
		if wait "$pid_r" && wait "$pid_g" && [ -s rtl/trace.txt ] && [ -s gate/trace.txt ] && ! grep -q -E 'FATAL|not modelled' gate/sim.log rtl/sim.log; then
			if python3 "$ROOT/scripts/trace_cmp.py" rtl/trace.txt gate/trace.txt > trace_cmp.out 2>&1 && grep -q '^CHECK PASS' trace_cmp.out; then
				grep '^HIP' rtl/sim.log | sort > rtl/hip.txt || true; grep '^HIP' gate/sim.log | sort > gate/hip.txt || true
				if cmp -s rtl/hip.txt gate/hip.txt; then cat trace_cmp.out; exit 0; fi
			fi
		fi
		# On any Verilator compile issue or mismatch, fall back to exact 4-state iverilog for authoritative verdict
	fi
	run_rtl_iv & pid_r=$!
	( cd gate && iverilog -g2012 "${INC[@]}" "${P[@]}" -o sim gate_raw.v gate.v "$ROOT/lib/ecp5/trellis_slice_sim.v" \
		"$ROOT/lib/ecp5/ebr_sim.v" "$ROOT/lib/ecp5/dsp_sim.v" "${HARD[@]}" "$CELLS" ../tb.v 2> iverilog.log && vvp -n sim "${guard[@]}" > sim.log ) & pid_g=$!
	wait "$pid_r" || { echo "CHECK FAIL: RTL simulation: $(grep -m1 -E 'error|Unknown' rtl/iverilog.log | cut -c1-180)"; exit 1; }
	wait "$pid_g" || { echo "CHECK FAIL: gate simulation: $(cat gate/iverilog.log gate/sim.log 2> /dev/null | grep -m1 -iE 'error|fatal|not modelled')"; exit 0; }
	if ! try_replay ecp5 "$YOSYS_LATTICE" "${CHECK_CYCLES:-20000}" "$SHARE/ecp5/cells_sim.v"; then
		( cd gate && vvp -n sim > sim.log ) || { echo "CHECK FAIL: gate simulation: $(tail -1 gate/sim.log)"; exit 1; }
	fi
	if grep -q -E 'FATAL|not modelled' gate/sim.log; then echo "CHECK FAIL: $(grep -m1 -E 'FATAL|not modelled' gate/sim.log)"; exit 0; fi
	if grep -q -E 'FATAL|not modelled' rtl/sim.log; then echo "CHECK FAIL: $(grep -m1 -E 'FATAL|not modelled' rtl/sim.log)"; exit 0; fi
	# stand-ins of blocks without behaviour: every input sequence as on the RTL side
	grep '^HIP' rtl/sim.log | sort > rtl/hip.txt || true; grep '^HIP' gate/sim.log | sort > gate/hip.txt || true
	cmp -s rtl/hip.txt gate/hip.txt || { echo "CHECK FAIL: inputs of a block differ ($(diff rtl/hip.txt gate/hip.txt | grep -m1 '^[<>]' | cut -c1-80))"; exit 0; }
else
	"$ICEBOX_VLOG" -c -n "$TOP" -d "$(vlog_pkg)" -p "$D/pins.pcf" "$A" > gate/gate.v
	run_rtl_iv & pid_r=$!
	# Only a flat binary circuit qualifies. Replay the exact stimulus from the
	# RTL run and cross-check against the first 64 samples from Icarus. Return
	# to the full Icarus run on any unsupported case, error or trace mismatch.
	( cd gate && iverilog -g2012 "${P[@]}" -o sim gate.v "$CELLS" ../tb.v 2> iverilog.log && vvp -n sim "${guard[@]}" > sim.log ) & pid_g=$!
	wait "$pid_r" || { echo "CHECK FAIL: RTL simulation: $(grep -m1 -E 'error|Unknown' rtl/iverilog.log | cut -c1-180)"; exit 1; }
	wait "$pid_g" || { echo "CHECK FAIL: gate simulation: $(cat gate/iverilog.log gate/sim.log 2> /dev/null | grep -m1 -iE 'error|fatal')"; exit 0; }
	if ! try_replay ice40 "$YOSYS" "${CHECK_CYCLES:-20000}"; then
		( cd gate && vvp -n sim > sim.log ) || { echo "CHECK FAIL: gate simulation: $(tail -1 gate/sim.log)"; exit 1; }
	fi
	# cells without outputs (SB_WARMBOOT, SB_LED_DRV_CUR...): their input sequences, which no trace shows, as on the RTL side
	grep '^HIP' rtl/sim.log | sort > rtl/hip.txt || true; grep '^HIP' gate/sim.log | sort > gate/hip.txt || true
	cmp -s rtl/hip.txt gate/hip.txt || { echo "CHECK FAIL: inputs of a block differ ($(diff rtl/hip.txt gate/hip.txt | grep -m1 '^[<>]' | cut -c1-80))"; exit 0; }
fi
python3 "$ROOT/scripts/trace_cmp.py" rtl/trace.txt gate/trace.txt

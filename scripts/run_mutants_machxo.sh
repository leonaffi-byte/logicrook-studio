#!/usr/bin/env bash
# run_mutants_machxo.sh <results file> <design:kinds ...>   (WSL) proves that check_machxo.sh catches planted errors: each kind
# (mutate_machxo.py) goes into the routed text configuration of a design already built by run_machxo.sh, is packed with ecppack
# and must give CHECK FAIL. Also the unchanged bitstream (must PASS), and a bitstream that does not belong to its configuration
# (must FAIL). <design:kinds> = crc8_xo2:lut,arc,sd or a design alone for all kinds it has. NTH picks more places per kind
# (default 3), JOBS the parallel checks (default 6). Env RUN: the run_machxo.sh tag (default machxo_build). A kind with nothing to
# mutate in a design is reported as n/a, a change that leaves the bitstream as it was as NOTPLANTED, one whose output is unchanged
# by a place as ESCAPED with the place: every escape to explain (escapes_machxo.sh).
set -uo pipefail
ulimit -c 0
source "$(dirname "$0")/env.sh"
OUT="$1"; shift
RUN="${RUN:-machxo_build}"; B=/root/par/machxo-nexus/run/$RUN; W=/root/par/machxo-nexus/mutants/$RUN
ALL="lut ccu2 sd regset cemux clkmux lsr arc ebr_init ebr_width ebr_wm ebr_clk dpram osc_freq pll_op_div pll_fb_div pll_phase pll_path pll_fb_arc gsr_off gsr_pol arc_del tri_arc tri_mux iol_regset iol_clk iol_mode iol_lsr iol_ce iol_oreg latch latch_clk dcm_arc"
NTH="${NTH:-3}"; JOBS="${JOBS:-6}"
mkdir -p "$W"
one() {	# design kind place
	local d="$1" k="$2" n="$3"
	local m="$W/$d/$k.$n"; mkdir -p "$m"
	if ! python3 "$ROOT/scripts/mutate_machxo.py" "$k" "$B/$d/design.config" "$m/design.config" "$n" 2> "$m/mutate.log"; then
		echo "$d $k $n n/a $(tail -1 "$m/mutate.log" | cut -c1-80)"; rm -rf "$m"; return
	fi
	if ! "$ECPPACK" "$m/design.config" "$m/design.bit" > "$m/pack.log" 2>&1; then
		echo "$d $k $n PACKFAIL $(tail -1 "$m/pack.log" | cut -c1-120)"; rm -rf "$m"; return
	fi
	if cmp -s "$m/design.bit" "$B/$d/design.bit"; then echo "$d $k $n NOTPLANTED the bitstream did not change"; rm -rf "$m"; return; fi
	local r; r=$(bash "$ROOT/scripts/check_machxo.sh" "$ROOT/designs/$d" "$m/design.bit" "$m/check" 2>&1 | tail -1 | cut -c1-160)
	case "$r" in
	"CHECK FAIL"*) echo "$d $k $n CAUGHT $r" ;;
	"CHECK PASS"*) echo "$d $k $n ESCAPED $r" ;;
	*) echo "$d $k $n ERROR $r" ;;
	esac
	rm -rf "$m"	# disk: the outcome line is all that is kept
}
for spec in "$@"; do
	d=${spec%%:*}; kinds=$ALL; [ "$spec" != "$d" ] && kinds=$(echo "${spec#*:}" | tr ',' ' ')
	mkdir -p "$W/$d"
	# the unchanged build must pass
	cp "$B/$d/design.config" "$W/$d/design.config"; cp "$B/$d/design.bit" "$W/$d/design.bit"
	echo "$d base 0 $(bash "$ROOT/scripts/check_machxo.sh" "$ROOT/designs/$d" "$W/$d/design.bit" "$W/$d/check" 2>&1 | tail -1 | cut -c1-160)"
	# a configuration that does not pack to the bitstream
	mkdir -p "$W/$d/mismatch"; cp "$B/$d/design.bit" "$W/$d/mismatch/design.bit"
	python3 "$ROOT/scripts/mutate_machxo.py" lut "$B/$d/design.config" "$W/$d/mismatch/design.config" 0
	echo "$d mismatch 0 $(bash "$ROOT/scripts/check_machxo.sh" "$ROOT/designs/$d" "$W/$d/mismatch/design.bit" "$W/$d/mismatch/check" 2>&1 | tail -1 | cut -c1-160)"
	rm -rf "$W/$d/check" "$W/$d/mismatch"
	for k in $kinds; do
		for n in $(seq 0 $((NTH - 1))); do
			while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
			one "$d" "$k" "$n" &
		done
	done
	wait
done | tee "$OUT.tmp"
{
	echo "# design kind place outcome ...   caught $(grep -c ' CAUGHT ' "$OUT.tmp"), escaped $(grep -c ' ESCAPED ' "$OUT.tmp"), n/a $(grep -c ' n/a ' "$OUT.tmp"), pack fail $(grep -c ' PACKFAIL ' "$OUT.tmp"), not planted $(grep -c ' NOTPLANTED ' "$OUT.tmp"), error $(grep -c ' ERROR ' "$OUT.tmp")"
	cat "$OUT.tmp"
} > "$OUT"; rm -f "$OUT.tmp"

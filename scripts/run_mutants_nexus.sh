#!/usr/bin/env bash
# run_mutants_nexus.sh <results file> <design[:kinds] ...>   (WSL) proves that check_nexus.sh catches planted errors. Each kind (mutate_nexus.py) goes into the routed text
# configuration of a design built by run_nexus.sh, is packed with prjoxide and must give CHECK FAIL. Also the unchanged bitstream (must PASS) and another design's bitstream
# (must FAIL). NTH: places per kind (default 3), JOBS: parallel checks (default 3), RUN: the run_nexus.sh tag (default nexus_build), FOREIGN: the design whose bitstream is the
# wrong one (default crc8_lifcl). MEMGATE, MB: the memory gate before each check. Lines: n/a nothing to mutate, PACKFAIL prjoxide refused the text, NOTPLANTED the bitstream did not change, CAUGHT (trace or refused), ESCAPED.
# An escape carries its evidence against the unchanged design: the decompiled netlist (same or differs) and the gate's output trace, also in the bits the RTL leaves unknown
# (same = no effect reached an output under this stimulus; differs = the comparison masked it).
set -uo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
OUT="$1"; shift
RUN="${RUN:-nexus_build}"; B=/root/par/nexus/run/$RUN; W=/root/par/nexus/mutants/$RUN
export NEXUS_CACHE="${NEXUS_CACHE:-/root/par/nexus/cache}"
ALL="lut lut1 ccu2 sd regset cemux clkmux lsrmux srmode ramk ramwre arc arcdel arcdsp iobase tmux ebr_init ebr_widthw ebr_widthr ebr_reset ebr_clk ebr_ce ebr_we ebr_cs ebr_outreg ebr_mode dsp_in dsp_out dsp_reset dsp_rstmux dsp_cemux dsp_clk dsp_lane dsp_wide dsp_m18on dsp_pre acc_mode acc_reg acc_ctl acc_fix lram_init lram_ctl lram_fix dcs_mode dcc"
NTH="${NTH:-3}"; JOBS="${JOBS:-3}"; FOREIGN="${FOREIGN:-crc8_lifcl}"
mkdir -p "$W"
one() {	# design kind place
	local d="$1" k="$2" n="$3"
	local m="$W/$d/$k.$n"; mkdir -p "$m"
	if ! python3 "$ROOT/scripts/mutate_nexus.py" "$k" "$B/$d/design.fasm" "$m/design.fasm" "$n" 2> "$m/mutate.log"; then
		echo "$d $k $n n/a $(tail -1 "$m/mutate.log" | cut -c1-80)"; rm -rf "$m"; return
	fi
	if ! "$PRJOXIDE" pack "$m/design.fasm" "$m/design.bit" > "$m/pack.log" 2>&1; then
		echo "$d $k $n PACKFAIL $(tail -1 "$m/pack.log" | cut -c1-120)"; rm -rf "$m"; return
	fi
	if cmp -s "$m/design.bit" "$B/$d/design.bit"; then echo "$d $k $n NOTPLANTED the bitstream did not change: $(diff "$B/$d/design.fasm" "$m/design.fasm" | grep '^[<>]' | head -2 | cut -c1-70 | tr '\n' ';')"; rm -rf "$m"; return; fi
	[ -z "${MEMGATE:-}" ] || bash "$MEMGATE" "${MB:-1200}" > /dev/null
	local r; r=$(bash "$ROOT/scripts/check_nexus.sh" "$ROOT/designs/$d" "$m/design.bit" "$m/check" 2>&1 | tail -1 | cut -c1-140)
	local line; line=$(diff "$B/$d/design.fasm" "$m/design.fasm" | grep '^[<>]' | head -2 | sed 's/^. //' | cut -c1-70 | tr '\n' ';')
	case "$r" in
	"CHECK FAIL: first difference"*) echo "$d $k $n CAUGHT trace $r" ;;
	"CHECK FAIL"*) echo "$d $k $n CAUGHT refused $r" ;;
	"CHECK PASS"*)
		local b="$W/$d/base/check"
		local nl=differs tr=differs
		cmp -s <(sed -E 's/ebr_R[0-9]+C[0-9]+\.mem//' "$b/gate/gate_raw.v" | sort) <(sed -E 's/ebr_R[0-9]+C[0-9]+\.mem//' "$m/check/gate/gate_raw.v" | sort) && nl=same
		cmp -s "$b/gate/trace.txt" "$m/check/gate/trace.txt" && tr=same
		local cy; cy=$(diff "$b/gate/trace.txt" "$m/check/gate/trace.txt" | grep -c '^<' || true)
		echo "$d $k $n ESCAPED netlist=$nl trace=$tr cycles_differ=$cy | $line | $r" ;;
	*) echo "$d $k $n ERROR $r" ;;
	esac
	rm -rf "$m"	# disk: the outcome line is what is kept
}
for spec in "$@"; do
	d=${spec%%:*}; kinds=$ALL; [ "$spec" != "$d" ] && kinds=$(echo "${spec#*:}" | tr ',' ' ')
	rm -rf "$W/$d"; mkdir -p "$W/$d/base"
	cp "$B/$d/design.bit" "$W/$d/base/design.bit"
	echo "$d base 0 $(bash "$ROOT/scripts/check_nexus.sh" "$ROOT/designs/$d" "$W/$d/base/design.bit" "$W/$d/base/check" 2>&1 | tail -1 | cut -c1-140)"
	if [ "$d" != "$FOREIGN" ] && [ -f "$B/$FOREIGN/design.bit" ]; then
		mkdir -p "$W/$d/foreign"; cp "$B/$FOREIGN/design.bit" "$W/$d/foreign/design.bit"
		echo "$d foreign 0 $(bash "$ROOT/scripts/check_nexus.sh" "$ROOT/designs/$d" "$W/$d/foreign/design.bit" "$W/$d/foreign/check" 2>&1 | tail -1 | cut -c1-140)"
		rm -rf "$W/$d/foreign"
	fi
	for k in $kinds; do
		for n in $(seq 0 $((NTH - 1))); do
			while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
			one "$d" "$k" "$n" &
		done
	done
	wait
	rm -rf "$W/$d"
done | tee "$OUT.tmp"
{
	echo "# design kind place outcome ...   caught $(grep -c ' CAUGHT ' "$OUT.tmp"), escaped $(grep -c ' ESCAPED ' "$OUT.tmp"), n/a $(grep -c ' n/a ' "$OUT.tmp"), not planted $(grep -c ' NOTPLANTED ' "$OUT.tmp"), pack fail $(grep -c ' PACKFAIL ' "$OUT.tmp"), error $(grep -c ' ERROR ' "$OUT.tmp")"
	cat "$OUT.tmp"
} > "$OUT"; rm -f "$OUT.tmp"

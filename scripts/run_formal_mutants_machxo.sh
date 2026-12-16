#!/usr/bin/env bash
# run_formal_mutants_machxo.sh <results file> <design:kinds[:places]...>   (WSL) proves that the formal check catches planted errors, and settles the planted errors the
# simulation misses: each kind (mutate_machxo.py) goes into the routed text configuration of a design built by run_machxo.sh with KEEP=1, is packed with ecppack and goes
# through equiv_machxo.sh against the unchanged netlist and routed nets. EQUIV FAIL = caught; EQUIV PASS = the change has no function under the formal check's assumptions;
# a refusal ("not covered", "not modelled") proves nothing and is counted apart.
# <places>: the places to mutate separated by "+" (default 0 .. NTH-1). Also the unchanged build, which must pass. Env: RUN (the tag, default machxo_cov), NTH (default 3), JOBS (default 3).
set -uo pipefail
source "$(dirname "$0")/env.sh"
OUT="$1"; shift
RUN="${RUN:-machxo_cov}"; B=/root/par/machxo-nexus/run/$RUN; W=/root/par/machxo-nexus/fmut/$RUN
NTH="${NTH:-3}"; JOBS="${JOBS:-3}"
mkdir -p "$W"
prepare() {	# design: synthesis result and routed netlist of the kept run
	local d="$1"
	[ -f "$B/$d/formal/routed.ok" ] && return 0
	local r; r=$(bash "$ROOT/scripts/formal_machxo.sh" "$ROOT/designs/$d" "$B/$d" 2>&1 | tail -1 | cut -c1-200)
	echo "$d base 0 $r"
	touch "$B/$d/formal/routed.ok"
}
one() {	# design kind place
	local d="$1" k="$2" n="$3"
	local m="$W/$d/$k.$n"; rm -rf "$m"; mkdir -p "$m"
	if ! python3 "$ROOT/scripts/mutate_machxo.py" "$k" "$B/$d/design.config" "$m/design.config" "$n" 2> "$m/mutate.log"; then
		echo "$d $k $n n/a $(tail -1 "$m/mutate.log" | cut -c1-80)"; rm -rf "$m"; return
	fi
	if ! "$ECPPACK" "$m/design.config" "$m/design.bit" > "$m/pack.log" 2>&1; then
		echo "$d $k $n PACKFAIL $(tail -1 "$m/pack.log" | cut -c1-120)"; rm -rf "$m"; return
	fi
	if cmp -s "$m/design.bit" "$B/$d/design.bit"; then echo "$d $k $n NOTPLANTED"; rm -rf "$m"; return; fi
	local vi s; read -r vi _ _ s _ < "$B/$d/best.txt"
	local r; r=$(bash "$ROOT/scripts/equiv_machxo.sh" "$ROOT/designs/$d" "$(cat "$B/$d/$vi/synth.txt")" "$B/$d/formal/s$s.json" "$m/design.bit" "$m/equiv" 2>&1 | tail -1 | cut -c1-200)
	case "$r" in
	*"not covered"*|*"not modelled"*) echo "$d $k $n REFUSED $r" ;;
	"EQUIV FAIL"*) echo "$d $k $n CAUGHT $r" ;;
	"EQUIV PASS"*) echo "$d $k $n PROVEN-SAME $r" ;;
	*) echo "$d $k $n ERROR $r" ;;
	esac
	rm -rf "$m"
}
for spec in "$@"; do
	IFS=: read -r d kinds places <<< "$spec"
	mkdir -p "$W/$d"
	prepare "$d"
	for k in $(echo "$kinds" | tr ',' ' '); do
		for n in $(if [ -n "$places" ]; then echo "$places" | tr '+' ' '; else seq 0 $((NTH - 1)); fi); do
			while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
			one "$d" "$k" "$n" &
		done
	done
	wait
done | tee "$OUT.tmp"
{
	echo "# design kind place outcome ...   caught $(grep -c ' CAUGHT ' "$OUT.tmp"), same $(grep -c ' PROVEN-SAME ' "$OUT.tmp"), refused $(grep -c ' REFUSED ' "$OUT.tmp"), n/a $(grep -c ' n/a ' "$OUT.tmp"), pack fail $(grep -c ' PACKFAIL ' "$OUT.tmp"), not planted $(grep -c ' NOTPLANTED ' "$OUT.tmp")"
	cat "$OUT.tmp"
} > "$OUT"; rm -f "$OUT.tmp"

#!/usr/bin/env bash
# run_equiv_nexus.sh <results file> <run tag> <design[:kind[.place],kind...] ...>   (WSL) the formal check (equiv_nexus.sh) on builds of run_nexus.sh, then on planted errors (mutate_nexus.py) in
# each design: one line per run. A planted error must end in EQUIV FAIL. NOTPLANTED when the bitstream did not change. Designs with a REFUSE file must be refused (status 1). JOBS parallel
# runs (default 2), MB the memory asked of the gate for each (default 3000; the gate is memgate.sh, set MEMGATE to it), TMO seconds per proof (default 1800; a proof that runs out is
# "UNFINISHED", neither pass nor fail).
set -uo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
OUT="$1"; TAG="$2"; shift 2
B=/root/par/nexus/run/$TAG; W=/root/par/nexus/equiv/$TAG; mkdir -p "$W"
JOBS="${JOBS:-2}"; MB="${MB:-3000}"; TMO="${TMO:-1800}"
gate() { [ -z "${MEMGATE:-}" ] || bash "$MEMGATE" "$MB" > /dev/null; }
proof() {	# design, bit, work: prints the result, status as equiv_nexus.sh or 124
	gate
	local r rc
	r=$(timeout "$TMO" bash "$ROOT/scripts/equiv_nexus.sh" "$ROOT/designs/$1" "$B/$1" "$2" "$3" 2>&1 | tail -1 | cut -c1-240); rc=${PIPESTATUS[0]}
	[ -n "$r" ] || r="UNFINISHED after $TMO s"
	echo "$r"
}
one() {
	local spec="$1" d="${1%%:*}" kinds="" r line
	[ "$spec" = "$d" ] || kinds="${spec#*:}"
	r=$(proof "$d" "$B/$d/design.bit" "$W/$d/base")
	if [ -e "$ROOT/designs/$d/REFUSE" ]; then
		case "$r" in *refused*|*"not modelled"*|*"no model"*) line="REFUSED as it must" ;; *) line="NOT REFUSED" ;; esac
		echo "$d base $line | $r"
	else
		echo "$d base | $r"
	fi
	local kn k n
	for kn in ${kinds//,/ }; do
		k="${kn%.*}"; n=0; [ "$k" = "$kn" ] || n="${kn##*.}"	# kind or kind.place
		local m="$W/$d/$kn"; mkdir -p "$m"
		if ! python3 "$ROOT/scripts/mutate_nexus.py" "$k" "$B/$d/design.fasm" "$m/design.fasm" "$n" 2> "$m/mutate.log"; then echo "$d $kn n/a $(tail -1 "$m/mutate.log" | cut -c1-80)"; continue; fi
		"$PRJOXIDE" pack "$m/design.fasm" "$m/design.bit" > "$m/pack.log" 2>&1 || { echo "$d $kn PACKFAIL"; continue; }
		if cmp -s "$m/design.bit" "$B/$d/design.bit"; then echo "$d $kn NOTPLANTED"; continue; fi
		r=$(proof "$d" "$m/design.bit" "$m/equiv")
		case "$r" in
		"EQUIV FAIL"*) echo "$d $kn CAUGHT | $r" ;;
		"EQUIV PASS"*) echo "$d $kn ESCAPED | $r; $(diff "$B/$d/design.fasm" "$m/design.fasm" | grep '^[<>]' | head -2 | sed 's/^. //' | cut -c1-70 | tr '\n' ';')" ;;
		*) echo "$d $kn OTHER | $r" ;;
		esac
		rm -rf "$m/equiv/gate/sim"
	done
}
: > "$OUT.tmp"
running=0
for s in "$@"; do
	one "$s" >> "$OUT.tmp" &
	running=$((running + 1))
	if [ "$running" -ge "$JOBS" ]; then wait -n; running=$((running - 1)); fi
done
wait
sort "$OUT.tmp" > "$OUT"; rm -f "$OUT.tmp"
cat "$OUT"

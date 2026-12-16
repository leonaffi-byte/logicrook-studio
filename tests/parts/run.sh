#!/usr/bin/env bash
# run.sh [design ...]   (WSL) tests/parts/run_one.sh on the part matrix designs (default: all designs/part_*), JOBS at a time (default 2), all result lines in
# <WORK>/results.txt (WORK default /root/par/ice40-parts/run). MEMGATE=<script> waits for free memory before each design (the machine's memory gate). LM parts are left out when
# NO_LM=1. A design with a result line newer than its design.cfg and reference is not run again.
set -uo pipefail
prlimit --core=1 --pid $$ > /dev/null 2>&1
H="$(cd "$(dirname "$0")" && pwd)"; ROOT="$H/../.."
W="${WORK:-/root/par/ice40-parts/run}"; mkdir -p "$W"
[ $# = 0 ] && set -- $(cd "$ROOT/designs" && ls -d part_*)
export SEEDN="${SEEDN:-2}" H W ROOT MEMGATE="${MEMGATE:-}"
one() {
	d="$1"; r="$W/$d/result.txt"
	if [ -f "$r" ] && [ "$r" -nt "$ROOT/designs/$d/design.cfg" ] && { [ ! -e "$ROOT/designs/$d/iceref" ] || [ "$r" -nt "$ROOT/designs/$d/iceref" ]; } && [ "${FORCE:-0}" != 1 ]; then return; fi
	if [ -n "$MEMGATE" ]; then
		case "$d" in *hx4k*|*lp4k*|*hx8k*|*lp8k*|*up*) bash "$MEMGATE" 1500 ;; *) bash "$MEMGATE" 700 ;; esac
	fi
	# the pin designs need few cycles: every input changes every cycle. The feature designs (gen_lm.py) keep check.sh's 20000.
	case "$d" in part_*) export CHECK_CYCLES=2000 ;; *) unset CHECK_CYCLES ;; esac
	bash "$H/run_one.sh" "$d" "$W" > /dev/null 2>&1
}
export -f one
printf '%s\n' "$@" | { [ "${NO_LM:-0}" = 1 ] && grep -v '^part_lm' || cat; } | xargs -P "${JOBS:-2}" -I{} bash -c 'one {}'
for d in "$@"; do cat "$W/$d/result.txt" 2> /dev/null || echo "$d | no result"; done > "$W/results.txt"
wc -l "$W/results.txt"

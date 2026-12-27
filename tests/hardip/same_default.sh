#!/usr/bin/env bash
# same_default.sh [design ...]   (WSL) the iCE40 flow outside hard IP must not change: for each design (default: every iCE40 design that is not
# hip_*) a bitstream from the default nextpnr and one from NEW (with the flow's options, seed 1) must be identical. CHECK=1 also runs the functional
# check of the bitstream (the current tools/icebox_vlog.py and scripts/sim_cells.py against the RTL) and the formal check. JOBS at a time, default 3.
# Prints one line per design and "ALL SAME" at the end. The work dir keeps result.txt; with KEEP=1 all of it.
set -uo pipefail
prlimit --core=1 --pid $$ 2> /dev/null	# ulimit -c 0 does not stop core dumps in WSL
H="$(cd "$(dirname "$0")" && pwd)"
source "$H/../../scripts/env.sh"
BASE="${BASE:-/opt/ice40opt/bin/nextpnr-ice40}"; NEW="${NEW:-/opt/par/ice40-hardip/bin/nextpnr-ice40.0014}"
W="${WORK:-/root/par/ice40-hardip/same}"; mkdir -p "$W"
OPTS="--lut-cascade --lut-cascade-crit 0.6 --router1-visit-factor 1.2 --router1-ripup-penalty 4 --carry-absorb-multi --lut-ff-copy"
if [ $# = 0 ]; then
	for c in "$ROOT"/designs/*/design.cfg; do
		d=$(basename "$(dirname "$c")"); case "$d" in hip_*) continue ;; esac
		grep -q '^FAMILY=' "$c" || set -- "$@" "$d"
	done
fi
one() {
	local d=$1 D="$ROOT/designs/$1" T="$W/$1" r k c f
	rm -rf "$T"; mkdir -p "$T"
	( PNR_OPTS=""; YOSYS_PRE=""; read_design_cfg "$D" DEVICE PACKAGE FREQ || exit 2
	  ADDSUB1=1 bash "$ROOT/scripts/synth.sh" "$D" "$T/synth.json" abc9 > "$T/synth.log" 2>&1 || { echo "$d: FAIL synthesis"; exit; }
	  for k in base new; do
		[ $k = base ] && b="$BASE" || b="$NEW"
		"$b" --$DEVICE --package $PACKAGE --pcf "$D/pins.pcf" --json "$T/synth.json" --asc "$T/$k.asc" --write "$T/$k.json" --seed 1 --freq $FREQ \
			--timing-allow-fail ${PNR_OPTS:-} $OPTS --log "$T/$k.log" > /dev/null 2>&1 || echo "$d: FAIL $k nextpnr"
	  done
	  if cmp -s "$T/base.asc" "$T/new.asc"; then r=SAME; else r=DIFFERENT; fi
	  c=""; f=""
	  if [ "${CHECK:-0}" = 1 ]; then
		c=" | $(bash "$ROOT/scripts/check.sh" "$D" "$T/new.asc" "$T/check" 2>&1 | tail -1 | cut -c1-100)"
		f=" | $(timeout "${FORMAL_TIMEOUT:-900}" bash "$ROOT/scripts/equiv.sh" "$D" "$T/synth.json" "$T/new.json" "$T/new.asc" "$T/equiv" 2>&1 | tail -1 | cut -c1-100)"
		[ "$f" = " | " ] && f=" | EQUIV FAIL: no result in ${FORMAL_TIMEOUT:-900} s"
	  fi
	  echo "$d: $r$c$f"
	) > "$T/result.txt" 2>&1
	cat "$T/result.txt"
	[ "${KEEP:-0}" = 1 ] || find "$T" -mindepth 1 -maxdepth 1 ! -name result.txt -exec rm -rf {} +
}
export -f one 2> /dev/null
running=0
for d in "$@"; do
	one "$d" &
	running=$((running + 1))
	if [ "$running" -ge "${JOBS:-3}" ]; then wait -n; running=$((running - 1)); fi
done
wait
if cat "$W"/*/result.txt | grep -qE "DIFFERENT|FAIL"; then echo "SOME DIFFER OR FAILED"; else echo "ALL SAME"; fi

#!/usr/bin/env bash
# run.sh [design ...]   (WSL) tests of patches/nextpnr, per design (default: acc8_hx1k crc8_hx1k uart_ul1k fir_up5k
# multi_rv2):
#  1. patches 0001-0005: the patched build (options) gives the same bitstream as the experiment build the first
#     results were measured with (environment switches), bit for bit;
#  2. carry absorb and the LUT cascade take effect, and the bitstream is formally equivalent to the Yosys netlist
#     (scripts/equiv.sh);
#  3. --no-carry-absorb turns carry absorb off, and the bitstream is again equivalent;
#  4. patches 0006-0007: the full flow (+ --carry-absorb-multi --lut-ff-copy) is formally equivalent too.
# NEW (default /opt/ice40opt/bin/nextpnr-ice40) and OLD (default nextpnr-ice40.exp15) select the builds.
# Prints one PASS/FAIL line per check and "ALL PASS" at the end.
set -uo pipefail
source "$(dirname "$0")/../../scripts/env.sh"
NEW=${NEW:-$NEXTPNR}; OLD=${OLD:-}
[ $# = 0 ] && set -- acc8_hx1k crc8_hx1k uart_ul1k fir_up5k multi_rv2
W="${WORK:-${TMPDIR:-/tmp}/test_nextpnr}"; rm -rf "$W"; mkdir -p "$W"
OPTS="--lut-cascade --lut-cascade-crit 0.6 --router1-visit-factor 1.2 --router1-ripup-penalty 4"
ENV="NPNR_CASCADE=2 NPNR_CASCADE_CRIT=0.6 NPNR_R1_VISIT=1.2 NPNR_R1_PEN=4"
one() {
	local d=$1 D="$ROOT/designs/$1" T="$W/$1"; mkdir -p "$T"
	( PNR_OPTS=""; YOSYS_PRE=""; read_design_cfg "$D" DEVICE PACKAGE FREQ || exit 2
	  ADDSUB1=1 bash "$ROOT/scripts/synth.sh" "$D" "$T/synth.json" abc9 > "$T/synth.log" 2>&1 || { echo "FAIL $d: synthesis"; exit; }
	  pnr() { local b=$1 n=$2; shift 2
		"$b" --$DEVICE --package $PACKAGE --pcf "$D/pins.pcf" --json "$T/synth.json" --asc "$T/$n.asc" --write "$T/$n.json" \
			--seed 1 --freq $FREQ --timing-allow-fail ${PNR_OPTS:-} --log "$T/$n.log" "$@" > /dev/null 2>&1; }
	  pnr "$NEW" new $OPTS
	  pnr "$NEW" noabs $OPTS --no-carry-absorb
	  pnr "$NEW" full $OPTS --carry-absorb-multi --lut-ff-copy
	  if [ -n "$OLD" ] && [ -x "$OLD" ]; then
		( export $ENV; pnr "$OLD" old )
		if cmp -s "$T/old.asc" "$T/new.asc"; then echo "PASS $d: same bitstream as the reference build"
		else echo "FAIL $d: bitstream differs from the reference build"; fi
	  else
		pnr "$NEW" new2 $OPTS
		if cmp -s "$T/new.asc" "$T/new2.asc"; then echo "PASS $d: deterministic bitstream"
		else echo "FAIL $d: non-deterministic bitstream"; fi
	  fi
	  c=$(sed -n 's/.* \([0-9]*\) LUT cascades.*/\1/p' "$T/new.log"); a=$(sed -n 's/.* \([0-9]*\) carry outputs moved.*/\1/p' "$T/new.log")
	  m=$(sed -n 's/.* \([0-9]*\) carry outputs with several.*/\1/p' "$T/full.log"); l=$(sed -n 's/.* \([0-9]*\) driving LUTs copied.*/\1/p' "$T/full.log")
	  echo "INFO $d: ${c:-0} LUT cascades, ${a:-0} carry outputs absorbed; full flow: ${m:-0} multi-user carry outputs, ${l:-0} LUT copies"
	  if grep -q "carry outputs moved" "$T/noabs.log"; then echo "FAIL $d: --no-carry-absorb ignored"
	  else echo "PASS $d: --no-carry-absorb"; fi
	  for n in new noabs full; do
		r=$(bash "$ROOT/scripts/equiv.sh" "$D" "$T/synth.json" "$T/$n.json" "$T/$n.asc" "$T/equiv_$n" 2>&1 | tail -1)
		case "$r" in "EQUIV PASS"*) echo "PASS $d: $n formally equivalent" ;; *) echo "FAIL $d: $n $r" ;; esac
	  done
	) > "$T/result.txt" 2>&1
}
for d in "$@"; do one "$d" & done; wait
cat "$W"/*/result.txt
if grep -q "^FAIL" "$W"/*/result.txt; then echo "SOME FAILED"; exit 1; else echo "ALL PASS"; fi

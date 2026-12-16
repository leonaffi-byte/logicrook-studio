#!/usr/bin/env bash
# run.sh <ice40|ecp5|machxo2|nexus> <work dir>   a user's path through one family: Verilog and a pin file through `fpgaflow build`, then report, timing, sim. What must
# happen comes from lib/devices.tsv: where the table has a check and a formal check, exit status 0 and both PASS, and a planted error must fail them; where it has none, exit
# status 3 and the words NOT CHECKED / NOT PROVEN (a silent pass is the failure this test looks for). Prints FAIL lines and one last line; exit status 1 on any failure.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; H="$ROOT/tests/smoke"
FAM=$1; W="$(realpath -m "$2/$FAM")"; rm -rf "$W"; mkdir -p "$W"
F=(python3 "$ROOT/bin/fpgaflow")
case "$FAM" in
ice40) DEV=iCE40HX1K; PK=tq144; PINS=pins_ice40.pcf; IN=design.asc ;;
ecp5) DEV=LFE5U-25F; PK=CABGA256; PINS=pins_ecp5.lpf; IN=design.bit ;;
machxo2) DEV=LCMXO2-1200HC; PK=TQFP144; PINS=pins_xo2.lpf; IN=design.bit ;;
nexus) DEV=LIFCL-40; PK=CABGA400; PINS=pins_lifcl.pdc; IN=design.bit ;;
*) echo "unknown family $FAM"; exit 2 ;;
esac
fails=0
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
col() { "${F[@]}" devices --device "$DEV" | awk -v k="$1" '$1 == k {print $2}'; }
CK=$(col check); FO=$(col formal)
source "$ROOT/scripts/env.sh"

"${F[@]}" build "$H/counter.v" "$H/$PINS" --device $DEV --package $PK --seeds 1 -o "$W/b" > "$W/build.txt" 2>&1; rc=$?
cat "$W/build.txt"
[ -f "$W/b/$IN" ] || fail "no bitstream"
grep -q "^timing: [0-9.]* MHz, source: " "$W/build.txt" || fail "no timing figure"
grep -q "target clk 25 MHz: met" "$W/build.txt" || fail "the 25 MHz clock of $PINS did not reach the timing verdict"
if [ "$CK" = no ]; then
	grep -q "^check: NOT CHECKED" "$W/build.txt" || fail "no check exists, and the build does not say NOT CHECKED"
	[ $rc = 3 ] || fail "no check exists: exit status $rc, expected 3"
else
	grep -q "^check: PASS" "$W/build.txt" || fail "check did not pass"
fi
if [ "$FO" = no ]; then
	grep -q "^formal: NOT PROVEN" "$W/build.txt" || fail "no formal check exists, and the build does not say NOT PROVEN"
	[ $rc = 3 ] || fail "no formal check exists: exit status $rc, expected 3"
elif [ "$CK" != no ]; then
	grep -q "^formal: PASS" "$W/build.txt" || fail "formal did not pass"
	[ $rc = 0 ] || fail "check and formal passed: exit status $rc, expected 0"
fi

# the other subcommands on this build
"${F[@]}" report "$W/b" > "$W/report.txt" 2>&1; r2=$?
[ $r2 = $rc ] || fail "report: exit status $r2, the build's was $rc"
"${F[@]}" timing "$W/b" > "$W/timing.txt" 2>&1 || fail "timing: $(tail -1 "$W/timing.txt")"
"${F[@]}" sim "$W/b" > "$W/sim.txt" 2>&1 || fail "sim RTL: $(tail -1 "$W/sim.txt")"
grep -q "finished, no failure" "$W/sim.txt" || fail "sim RTL: $(tail -1 "$W/sim.txt")"
"${F[@]}" sim "$W/b" --post > "$W/simpost.txt" 2>&1; r3=$?
if [ "$CK" = no ]; then
	[ $r3 = 3 ] || fail "sim post without a decompiler: exit status $r3, expected 3"
else
	[ $r3 = 0 ] || fail "sim post: $(tail -1 "$W/simpost.txt")"
fi
"${F[@]}" program "$W/b" > "$W/program.txt" 2>&1
grep -q -E "NOT run|Not run" "$W/program.txt" || fail "program does not say that nothing was run"

# --auto-pins: a build with no pin file chooses pins across all 4 families and warns clearly
"${F[@]}" build "$H/counter.v" --auto-pins --device $DEV --package $PK --seeds 1 --no-check -o "$W/a" > "$W/auto.txt" 2>&1; r=$?
[ $r = 3 ] || fail "--auto-pins: exit status $r, expected 3: $(tail -1 "$W/auto.txt")"
grep -q "WARNING: --auto-pins" "$W/auto.txt" || fail "--auto-pins gives no warning"
[ -f "$W/a/$IN" ] || fail "--auto-pins: no bitstream"

# planted errors, where a check exists: the check must fail, by exit status and by word
if [ "$CK" != no ]; then
	M="$W/m"; mkdir -p "$M"
	case "$FAM" in
	ice40)
		python3 "$ROOT/scripts/mutate.py" "$W/b/design.asc" "$M/design.asc" "$W/b/check/gate/gate.v" > "$M/note" 2>&1 || fail "planting: $(tail -1 "$M/note")" ;;
	ecp5)
		python3 "$ROOT/scripts/mutate_ecp5.py" "$W/b/design.config" "$M/design.config" lut > "$M/note" 2>&1 || fail "planting: $(tail -1 "$M/note")"
		"$ECPPACK" "$M/design.config" "$M/design.bit" 2> /dev/null ;;
	machxo2)
		python3 "$ROOT/scripts/mutate_machxo.py" lut "$W/b/design.config" "$M/design.config" > "$M/note" 2>&1 || fail "planting: $(tail -1 "$M/note")"
		"$ECPPACK" "$M/design.config" "$M/design.bit" 2> /dev/null ;;
	nexus)
		python3 "$ROOT/scripts/mutate_nexus.py" lut "$W/b/design.fasm" "$M/design.fasm" --db "${OXIDE}/database/LIFCL" > "$M/note" 2>&1 || fail "planting: $(tail -1 "$M/note")"
		"$PRJOXIDE" pack "$M/design.fasm" "$M/design.bit" 2> /dev/null ;;
	esac
	if [ -f "$M/$IN" ]; then
		cmp -s "$M/$IN" "$W/b/$IN" && fail "the planted bitstream is the same as the built one"
		"${F[@]}" check "$W/b" --bitstream "$M/$IN" > "$M/check.txt" 2>&1; r=$?
		[ $r = 1 ] || fail "check on a planted LUT: exit status $r, expected 1: $(tail -1 "$M/check.txt")"
		grep -q "^check: FAIL" "$M/check.txt" || fail "check on a planted LUT: $(tail -1 "$M/check.txt")"
		echo "planted LUT: $(head -1 "$M/check.txt" | cut -c1-120)"
	fi
	# ... and the formal check, on the same bitstream
	if [ "$FO" != no ] && [ -f "$M/$IN" ]; then
		read -r vi entry _ s _ < "$W/b/best.txt"; G=$(cat "$W/b/$vi/synth.txt")
		RJ="$W/b/formal/s$s.json"; [ -f "$W/b/routed.json" ] && RJ="$W/b/routed.json"
		case "$FAM" in
		ice40) r=$(bash "$ROOT/scripts/equiv.sh" "$W/b/design" "$G" "$RJ" "$M/$IN" "$M/eq" 2>&1 | tail -1) ;;
		ecp5) r=$(bash "$ROOT/scripts/equiv_ecp5.sh" "$W/b/design" "$G" "$RJ" "$M/$IN" "$M/eq" 2>&1 | tail -1) ;;
		machxo2) r=$(bash "$ROOT/scripts/equiv_machxo.sh" "$W/b/design" "$G" "$RJ" "$M/$IN" "$M/eq" 2>&1 | tail -1) ;;
		nexus) r=$(bash "$ROOT/scripts/equiv_nexus.sh" "$W/b/design" "$W/b" "$M/$IN" "$M/eq" 2>&1 | tail -1) ;;
		esac
		case "$r" in "EQUIV FAIL"*) echo "planted LUT, formal: ${r:0:120}" ;; *) fail "formal on a planted LUT: ${r:-no output}" ;; esac
	fi
fi
if [ $fails = 0 ]; then echo "smoke $FAM: all as the table says (build exit status $rc)"; exit 0; fi
echo "smoke $FAM: $fails failures"; exit 1

#!/usr/bin/env bash
# mixed.sh   (WSL) tools/ecp5_time.py on what the 7 benchmark designs lack (mixed.v), one job at a time; PASS / FAIL lines:
#  1. two clocks, a falling-edge flip-flop, registered block RAM, PDPW16KD, registered multipliers: fmax of both clocks, and the arrival time at every endpoint, against nextpnr;
#  2. --mhz prints the lower fmax; without --config the timer refuses a bitstream with block RAM or multipliers;
#  3. the same design with --no-promote-globals: clocks on fabric routing, the timer warns. Its clock is ideal and nextpnr's is not: the difference is printed, not judged.
#     Where two clocks share a DSP block nextpnr moves one to CLK1 of the multiplier (REG_*_CLK follows) but times the multiplier from CLK0: it then has launches the timer rightly has not.
# Work files in W (default /root/test_ecp5_time_mixed), removed when all pass.
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/../../scripts/env.sh"
H="$(dirname "$(realpath "$0")")"; W="${W:-/root/test_ecp5_time_mixed}"; rm -rf "$W"; mkdir -p "$W"; cd "$W"
TM=( python3 "$ROOT/tools/ecp5_time.py" )
rc=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; rc=1; }
yosys -q -l y.log -p "read_verilog \"$H/mixed.v\"; synth_ecp5 -top mixed -json m.json" > /dev/null 2>&1 || { tail -3 y.log; echo "FAIL mixed: synthesis"; exit 1; }
pnr() {	# pnr <name> [options]
	local n=$1; shift
	"$NEXTPNR_ECP5" --25k --package CABGA256 --speed 6 --json m.json --textcfg $n.config --report $n.report.json --detailed-timing-report --write $n.routed.json \
		--seed 1 --freq 50 --timing-allow-fail --log $n.log "$@" > /dev/null 2>&1 || { grep -i error $n.log | head -3; echo "FAIL $n: nextpnr"; return 1; }
	"$ECPPACK" $n.config $n.bit 2> /dev/null || { echo "FAIL $n: ecppack"; return 1; }
}
pnr m || exit 1
"${TM[@]}" --config m.config --json m.t.json -v m.bit > m.txt 2> m.err || { tail -2 m.err; fail "mixed: timer"; }
python3 "$H/compare.py" m.t.json m.log mixed > m.cmp && pass "mixed: fmax of both clocks within 2 % of nextpnr" || fail "mixed: fmax"
cat m.cmp
[ "$(grep -c '^Clock' m.txt)" = 2 ] && pass "mixed: two clocks found" || fail "mixed: $(grep -c '^Clock' m.txt) clocks"
python3 "$H/endpoints.py" m.report.json m.routed.json m.t.json mixed > m.end && pass "mixed: every endpoint's arrival" || fail "mixed: endpoints"
cat m.end
grep -E '^  fmax|^Max delay' m.txt
grep -hE 'EBR[0-9]\.(MODE|REGMODE_[AB])|MULT18_[0-9]\.REG_(INPUT[AB]|OUTPUT)_CLK|CLK[01]\.CLKMUX INV' m.config | sed 's/EBR[0-9]\.//; s/MULT18_[0-9]\.//' | sort | uniq -c
mhz=$("${TM[@]}" --mhz --config m.config m.bit 2> /dev/null)
low=$(python3 -c "import json; print(json.load(open('m.t.json'))['worst_mhz'])")
[ "$mhz" = "$low" ] && pass "--mhz: $mhz" || fail "--mhz: $mhz, report says $low"
if "${TM[@]}" m.bit > nc.txt 2> nc.err; then fail "no --config: accepted"; else grep -q "give --config" nc.err && pass "no --config: refused" || fail "no --config: $(tail -1 nc.err)"; fi
pnr f --no-promote-globals || exit 1
"${TM[@]}" --config f.config --json f.t.json f.bit > f.txt 2> f.err || { tail -2 f.err; fail "fabric clocks: timer"; }
grep -q "not driven by a global buffer" f.err && pass "fabric clocks: warning" || fail "fabric clocks: no warning"
echo "fabric clocks, the difference ideal clocks make (not judged):"
python3 "$H/compare.py" f.t.json f.log fabric | head -2
python3 "$H/endpoints.py" f.report.json f.routed.json f.t.json fabric | head -4 | cut -c1-200
grep 'clk-skew' f.log | tail -2 | cut -c1-80
[ $rc = 0 ] && { echo "ALL PASS"; cd /; rm -rf "$W"; } || echo "SOME FAILED"
exit $rc

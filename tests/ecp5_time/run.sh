#!/usr/bin/env bash
# run.sh   (WSL) tests of tools/ecp5_time.py, one PASS / FAIL line each, "ALL PASS" at the end:
#  1. tiny.config (tiny.v, routed once by nextpnr, kept so that the numbers cannot move): the path checked by hand from the database, speed 6:
#       clk-to-q of the flip-flop                                         SLOGICB CLK -> Q0                 525
#       Q2_SLICE -> Q2             slice_internal 37.17 * 1.1 = 40.9      40
#       Q2 -> V01N0001             q_to_span1vn_n1 235.65 * 1.1 = 259.2   259
#       V01N0001 -> C0             span1vn_to_c_s1 169.02 * 1.1 = 185.9, + 1 * adder 156.8: 185 + 156     341
#       C0 -> C0_SLICE             slice_internal                         40
#       LUT                                                               SLOGICB C0 -> F0                  236
#       F0_SLICE -> F0             slice_internal                         40
#       F0 -> DI0                  no class in the database: default      50
#       DI0 -> DI0_SLICE           slice_internal                         40
#       setup                                                             SLOGICB DI0                         0
#                                                                         total 1571 ps = 636.54 MHz
#     and in --model db: 525 + 37.17 + 235.65 + (169.02 + 156.83) + 37.17 + 236 + 37.17 + 50 + 37.17 = 1521.2 ps = 657.4 MHz
#  2. the same with the capturing flip-flop's clock inverted (edited into the config): half a period, 500 / 1.571 = 318.27 MHz
#  3. carry chains of 8, 32 and 64 bits: carry delay on the critical path grows by 71 ps per slice; nextpnr's fmax within 2 %
#  4. LUT chains of 2, 8 and 16: LUT delay on the path is exactly K * 236 ps, and the path gets proportionally longer; nextpnr's fmax within 2 %
#  5. no clock in the design: "NA", not a number
#  6. mixed.sh: two clocks, falling edge, registered block RAM and multipliers, PDPW16KD, fabric clocks
# Runs up to 3, then 6 timers at once (1.2 GB each); mixed.sh one at a time. Work files in W (default /root/test_ecp5_time), removed when all pass.
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/../../scripts/env.sh"
H="$(dirname "$(realpath "$0")")"; W="${W:-/root/test_ecp5_time}"; rm -rf "$W"; mkdir -p "$W"; cd "$W"
TM=( python3 "$ROOT/tools/ecp5_time.py" )
rc=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; rc=1; }
near() { awk -v a="$1" -v b="$2" -v t="${3:-0.01}" 'BEGIN{d=a-b; if(d<0)d=-d; exit !(d<=t)}'; }

"$ECPPACK" "$H/tiny.config" tiny.bit 2> /dev/null || fail "tiny: ecppack"
( "${TM[@]}" --config "$H/tiny.config" --json tiny.json --dump tiny.dump tiny.bit > tiny.txt 2> tiny.err ) &
( "${TM[@]}" --model db --config "$H/tiny.config" --json tinydb.json tiny.bit > tinydb.txt 2> tinydb.err ) &
# capture flip-flop in SLICEA of R14C58: moved to the tile's other clock CLK1, inverted, same clock wire
sed -e '/^\.tile R14C58:PLC2/,/^$/{s/^arc: MUXCLK0 CLK0/arc: MUXCLK0 CLK1/;s/^arc: CLK0 S1_V02N0701/arc: CLK0 S1_V02N0701\narc: CLK1 S1_V02N0701/;s/^enum: SLICEA.MODE LOGIC/enum: CLK1.CLKMUX INV\nenum: SLICEA.MODE LOGIC/}' \
	"$H/tiny.config" > tinyinv.config
"$ECPPACK" tinyinv.config tinyinv.bit 2> /dev/null || fail "tiny, capture on the falling edge: ecppack"
( "${TM[@]}" --config tinyinv.config --json tinyinv.json tinyinv.bit > tinyinv.txt 2> tinyinv.err ) &
wait
jq() { python3 -c "import json,sys; r=json.load(open('$1')); print($2)"; }
near "$(jq tiny.json "r['worst_mhz']")" 636.54 && pass "tiny: 636.54 MHz, by hand" || fail "tiny: $(tail -1 tiny.txt)"
[ "$(jq tiny.json "list(r['fmax'].values())[0]['ps']")" = 1571 ] && pass "tiny: 1571 ps, by hand" || fail "tiny: path $(jq tiny.json "list(r['fmax'].values())[0]['ps']")"
[ "$(jq tiny.json "list(r['fmax'].values())[0]['split']")" = "{'clk-to-q': 525, 'logic': 236, 'carry': 0, 'routing': 810, 'setup': 0, 'source': 0}" ] && pass "tiny: split by kind" || fail "tiny: $(jq tiny.json "list(r['fmax'].values())[0]['split']")"
near "$(jq tinydb.json "list(r['fmax'].values())[0]['ps']")" 1521.2 0.1 && pass "tiny, model db: 1521.2 ps, by hand" || fail "tiny db: $(jq tinydb.json "list(r['fmax'].values())[0]['ps']")"
near "$(jq tinyinv.json "r['worst_mhz']")" 318.27 && pass "tiny, capture on the falling edge: half a period" || fail "tiny inv: $(tail -1 tinyinv.txt)"
grep -q "^1.571 ns  posedge .* -> posedge .*to R14C58_SLICEA.DI0" tiny.dump && pass "tiny: --dump lists the endpoint" || fail "tiny: --dump: $(head -1 tiny.dump)"
grep -q "posedge -> negedge" tinyinv.txt && pass "tiny, capture on the falling edge: reported as posedge -> negedge" || fail "tiny inv: edges: $(grep critical tinyinv.txt)"

build() {	# build <name> <file> <top> <parameter>
	yosys -q -l $1.ylog -p "read_verilog -lib +/ecp5/cells_bb.v; read_verilog \"$2\"; chparam -set $4 $3; synth_ecp5 -top $3 -json $1.json" > /dev/null 2>&1 || { echo "FAIL $1: synthesis"; return 1; }
	"$NEXTPNR_ECP5" --25k --package CABGA256 --speed 6 --json $1.json --textcfg $1.config --seed 1 --freq 100 --timing-allow-fail --log $1.log > /dev/null 2>&1 || { echo "FAIL $1: nextpnr"; return 1; }
	"$ECPPACK" $1.config $1.bit 2> /dev/null || { echo "FAIL $1: ecppack"; return 1; }
	"${TM[@]}" --config $1.config --json $1.t.json $1.bit > $1.txt 2> $1.err
}
for n in 8 32 64; do build c$n "$H/carrychain.v" carrychain "N $n" & done
for k in 2 8 16; do build l$k "$H/lutchain.v" lutchain "K $k" & done
wait
split() { jq "$1" "list(r['fmax'].values())[0]['split']['$2']"; }
ps() { jq "$1" "list(r['fmax'].values())[0]['ps']"; }
for x in c8 c32 c64 l2 l8 l16; do
	python3 "$H/compare.py" $x.t.json $x.log $x > $x.cmp || { fail "$x: more than 2 % from nextpnr: $(head -1 $x.cmp)"; continue; }
	pass "$x: within 2 % of nextpnr: $(head -1 $x.cmp | cut -d, -f1,2)"
done
c8=$(split c8.t.json carry); c32=$(split c32.t.json carry); c64=$(split c64.t.json carry)
near "$(awk -v a=$c32 -v b=$c8 'BEGIN{print (a-b)/12}')" 71 12 && near "$(awk -v a=$c64 -v b=$c8 'BEGIN{print (a-b)/28}')" 71 6 \
	&& pass "carry: 8 / 32 / 64 bits: $c8 / $c32 / $c64 ps on the path, 71 ps per slice" || fail "carry: $c8 / $c32 / $c64 ps"
for k in 2 8 16; do
	v=$(split l$k.t.json logic)
	[ "$v" = "$((k * 236))" ] && pass "LUT chain of $k: $v ps of LUTs on the path" || fail "LUT chain of $k: $v ps of LUTs, expected $((k * 236))"
done
p2=$(ps l2.t.json); p8=$(ps l8.t.json); p16=$(ps l16.t.json)
# routing varies per placement: 8 times the LUTs gives more than 2 and less than 8 times the path (K = 2 has the flip-flop's own time as well)
awk -v a=$p2 -v b=$p16 'BEGIN{exit !(b / a > 2 && b / a < 8)}' && awk -v a=$p2 -v b=$p8 -v c=$p16 'BEGIN{exit !(a < b && b < c)}' \
	&& pass "LUT chains: paths of $p2 / $p8 / $p16 ps grow with the chain" || fail "LUT chains: paths of $p2 / $p8 / $p16 ps"

# no flip-flop: a wire from a pin to a pin
cat > comb.v <<'EOF'
module comb(input a, input b, output y);
	assign y = a ^ b;
endmodule
EOF
yosys -q -p "read_verilog comb.v; synth_ecp5 -top comb -json comb.json" > /dev/null 2>&1
"$NEXTPNR_ECP5" --25k --package CABGA256 --speed 6 --json comb.json --textcfg comb.config --seed 1 --timing-allow-fail --log comb.log > /dev/null 2>&1
"$ECPPACK" comb.config comb.bit 2> /dev/null || fail "no clock: ecppack"
[ "$("${TM[@]}" --mhz --config comb.config comb.bit 2> /dev/null)" = NA ] && pass "no clock: NA" || fail "no clock: not NA"
bash "$H/mixed.sh" || rc=1
[ $rc = 0 ] && { echo "ALL PASS"; cd /; rm -rf "$W"; } || echo "SOME FAILED"
exit $rc

#!/usr/bin/env bash
# cmptree_equiv.sh   (WSL) proves lib/yosys/cmptree.v equal to Yosys' own comparison cells: every operator, signed and
# unsigned, equal and unequal widths, by SAT on a miter; then checks that a planted error is caught.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; YOSYS=${YOSYS:-yosys}
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
prove() {	# <map file> <op> <a width> <b width> <a signed> <b signed>
	local sa= sb=; [ "$5" = 1 ] && sa=signed; [ "$6" = 1 ] && sb=signed; cp "$1" "$T/map.v"	# no spaces in Yosys paths
	echo "module top(input $sa [$(($3-1)):0] a, input $sb [$(($4-1)):0] b, output y); assign y = a $2 b; endmodule" > "$T/t.v"
	"$YOSYS" -q -p "read_verilog $T/t.v; proc; rename top gold; read_verilog $T/t.v; proc; rename top gate;
		techmap -D CMP_MINW=1 -map $T/map.v gate; opt_clean; select -assert-none gate/t:\$lt gate/t:\$le gate/t:\$gt gate/t:\$ge; miter -equiv -flatten -make_assert gold gate miter;
		sat -verify -prove-asserts -show-ports miter" > "$T/log" 2>&1
}
fail=0; n=0
for op in "<" "<=" ">" ">="; do
	for w in "24 24" "63 63" "30 17" "17 30" "1 40" "33 33" "2 2" "3 3" "4 4" "5 5" "8 8" "4 9" "9 4" "1 4" "4 1"; do
		for s in "0 0" "1 1" "1 0"; do
			n=$((n + 1))
			prove "$ROOT/lib/yosys/cmptree.v" "$op" $w $s || { echo "FAIL $op widths $w signed $s"; fail=1; }
		done
	done
done
# a planted error (the leaf compare of one operator inverted) must fail
sed 's/(~ha \& hb)/(ha \& ~hb)/' "$ROOT/lib/yosys/cmptree.v" > "$T/bad.v"
if prove "$T/bad.v" "<" 24 24 0 0; then echo "FAIL: planted error not caught"; fail=1; fi
[ $fail = 0 ] && echo "PASS cmptree: $n comparisons equivalent, planted error caught" || exit 1

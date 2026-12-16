#!/usr/bin/env bash
# addsub1_equiv.sh   (WSL) proves lib/yosys/addsub1.cc: P + x + y, P + x - y, P - x + y, and P - x - y
# (1-bit unsigned x, y) across widths 1..32 by SAT on a miter; confirms each merges into one $alu and catches a planted error.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; YOSYS=${YOSYS:-yosys}; PLUGIN="$ROOT/lib/yosys/addsub1-033.so"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp "$PLUGIN" "$T/p.so"
prep="proc; opt_expr; opt_clean; wreduce"
prove() {	# <width> <expr gold> <expr gate> <check>
	local w=$1 eg=$2 et=$3 chk=$4
	echo "module top(input [$((w-1)):0] p, input x, input y, output [$((w-1)):0] q); assign q = $eg; endmodule" > "$T/gold.v"
	echo "module top(input [$((w-1)):0] p, input x, input y, output [$((w-1)):0] q); assign q = $et; endmodule" > "$T/gate.v"
	"$YOSYS" -q -m "$T/p.so" -p "read_verilog $T/gold.v; $prep; rename top gold; read_verilog $T/gate.v; $prep; rename top gate;
		cd gate; addsub1; opt_clean; $chk cd; miter -equiv -flatten -make_assert gold gate miter;
		sat -verify -prove-asserts -show-ports miter" > "$T/log" 2>&1
}
fail=0; n=0
for w in 1 2 4 8 16 32; do
	for e in "p + x + y" "p + x - y" "p - x + y" "p - x - y"; do
		n=$((n + 1))
		prove "$w" "$e" "$e" 'select -assert-count 1 t:$alu; select -assert-none t:$add t:$sub;' || { echo "FAIL w=$w expr=$e"; fail=1; }
	done
done
# planted error must fail
if prove 8 "p - x - y" "p - x + y" ""; then echo "FAIL: planted error not caught"; fail=1; fi
[ $fail = 0 ] && echo "PASS addsub1: $n cases equivalent and merged to 1 \$alu, planted error caught" || exit 1

#!/usr/bin/env bash
# shiftneg_equiv.sh   (WSL) proves lib/yosys/shiftneg.cc: dynamic bit and part selects on the left-hand side (ascending and
# descending ranges, lsb not 0, index wider than the vector, signed index), with and without the pass, by SAT on a miter;
# the plain unsigned bit write must lose its $shift; a wrong design must fail.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; YOSYS=${YOSYS:-yosys}; PLUGIN="$ROOT/lib/yosys/shiftneg-033.so"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cp "$PLUGIN" "$T/p.so"
prep="proc; opt_expr; opt_clean; wreduce"
prove() {	# <gold body> <gate body or ""> <decl> <yosys check on gate>
	local gate="${2:-$1}"
	echo "module top(input clk, $3, input d, input [3:0] v, output reg [23:0] y); always @* begin y = {6{v}}; $1 end endmodule" > "$T/gold.v"
	echo "module top(input clk, $3, input d, input [3:0] v, output reg [23:0] y); always @* begin y = {6{v}}; $gate end endmodule" > "$T/gate.v"
	"$YOSYS" -q -m "$T/p.so" -p "read_verilog $T/gold.v; $prep; rename top gold; read_verilog $T/gate.v; $prep; rename top gate;
		cd gate; shiftneg; opt_clean; $4 cd; miter -equiv -flatten -make_assert gold gate miter;
		sat -verify -prove-asserts -show-ports miter" > "$T/log" 2>&1
}
fail=0; n=0
none='select -assert-none t:$shift;'
for c in "y[i] = d;|input [3:0] i" "y[i] = d;|input [4:0] i" "y[i] = d;|input [7:0] i" "y[i] = d;|input [0:0] i" \
	"y[i +: 3] = {3{d}};|input [3:0] i" "y[i +: 3] = v[2:0];|input [4:0] i" "y[i -: 3] = v[2:0];|input [4:0] i"; do
	n=$((n + 1)); prove "${c%|*}" "" "${c#*|}" "" || { echo "FAIL equal: $c"; fail=1; }
done
# the front end's plain bit write must lose its $shift
n=$((n + 1)); prove "y[i] = d;" "" "input [3:0] i" "$none" || { echo "FAIL: \$shift left after the pass"; fail=1; }
# a signed index can be negative: must stay equal
n=$((n + 1)); prove "y[i] = d;" "" "input signed [3:0] i" "" || { echo "FAIL equal: signed index"; fail=1; }
# a planted error must fail
if prove "y[i] = d;" "y[i + 1] = d;" "input [3:0] i" ""; then echo "FAIL: planted error not caught"; fail=1; fi
[ $fail = 0 ] && echo "PASS shiftneg: $n cases equivalent, planted error caught" || exit 1

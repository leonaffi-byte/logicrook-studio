# run.sh <yosys> [case ...]   (WSL) each case of cases.v through synth_nexus, then the netlist (Yosys' own cell models, unconnected DSP pins tied by tie.py as nextpnr ties them) against the source, 3000 random cycles. RESULT 0 = same. cells.sh lists the DSP macros each netlist holds.
Y=${1:-/opt/par/nexus/yosys/bin/yosys}; shift
H=$(dirname "$0"); SH=$(dirname $(dirname $(realpath $Y)))/share/yosys
[ -d "$SH/lattice" ] || SH=/opt/par/nexus/yosys/share/yosys
W=/root/lmt/dspt; mkdir -p $W
CASES=${@:-$(grep -o '^module [A-Za-z0-9_]*' $H/cases.v | cut -d' ' -f2)}
for t in $CASES; do
	$Y -p "read_verilog $H/cases.v; hierarchy -top $t; synth_nexus -top $t; rename $t ${t}_syn; stat; write_json $W/$t.syn.json" > $W/$t.ylog 2>&1 || { echo "$t: synth failed $(grep -m1 ERROR $W/$t.ylog)"; continue; }
	python3 $H/tie.py $W/$t.syn.json $W/$t.tie.json && $Y -q -p "read_json $W/$t.tie.json; select ${t}_syn; write_verilog -noattr -selected $W/$t.syn.v" > $W/$t.y2log 2>&1 || { echo "$t: tie failed $(grep -m1 ERROR $W/$t.y2log)"; continue; }
	cells=$(sed -n "/Number of cells/,/^$/p" $W/$t.ylog | grep -oE "(MULT|PREADD|ACC)[A-Z0-9_]*" | sort -u | tr "
" " ")
	cat > $W/$t.tb.v <<EOF
module tb; reg clk = 0; reg [63:0] i = 0; wire [63:0] o1, o2; integer n, bad = 0;
	$t u1(clk, i, o1); ${t}_syn u2(clk, i, o2);
	initial begin
		for (n = 0; n < 3000; n = n + 1) begin
			i = {\$random, \$random}; #1 clk = 1; #1 clk = 0; #1;
			if (n > 4 && o1 !== o2) begin bad = bad + 1; if (bad == 1) \$display("first difference at %0d: %h %h", n, o1, o2); end
		end
		\$display("RESULT %0d", bad); \$finish;
	end
endmodule
EOF
	iverilog -g2012 -I$SH/lattice -o $W/$t.sim $H/cases.v $W/$t.syn.v $SH/lattice/cells_sim_nexus.v $W/$t.tb.v 2> $W/$t.iv || { echo "$t: iverilog $(head -1 $W/$t.iv)"; continue; }
	r=$(vvp -n $W/$t.sim | grep -E 'RESULT|first')
	echo "$t [$cells]: $(echo $r | tr '\n' ' ')"
done

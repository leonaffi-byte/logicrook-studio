# matrix part 1 (WSL, detached): Yosys vs Synplify netlist, both through nextpnr, same pins, 8 seeds parallel
exec > /root/matrix1.log 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; D="$P/designs/multi_rv2"; W=/root/gap/multi_rv2; mkdir -p $W
for v in ${VARIANTS:-yosys synplify}; do
	echo "== synth $v"; a=$(date +%s.%N); bash "$S/synth.sh" "$D" $W/$v.json $v || { echo "SYNTH FAIL $v"; tail -20 $W/$v.json.log; continue; }
	echo "synth time $(awk -v x=$(date +%s.%N) -v y=$a 'BEGIN{printf "%.1f", x-y}')s"
	echo "== pnr $v"; bash "$S/pnr.sh" "$D" $W/$v.json $W/pnr_$v
	grep -E "ICESTORM_LC:|ICESTORM_RAM:" $W/pnr_$v/s1.log
done
echo DONE

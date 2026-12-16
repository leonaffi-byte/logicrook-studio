# A/B of nextpnr changes over the suite (WSL, detached). CASES: "design:netlist" list; AB file: name|env|options
exec > ${LOG:-/root/ab.log} 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"
export NEXTPNR=${NEXTPNR:-/opt/ice40opt/bin/nextpnr-ice40.exp}
for c in ${CASES:-multi_rv2:yosys rv1_hx8k:y33 rv1_up5k:y33}; do
	d=${c%%:*}; n=${c#*:}; W=/root/gap/$d
	while IFS='|' read -r name envs opts; do
		[ -z "$name" ] && continue
		r=$(env $envs bash "$S/pnr.sh" "$P/designs/$d" $W/$n.json $W/ab_${n}_$name "1 2 3 4 5 6 7 8" -- $opts | grep SUMMARY)
		echo "$d $n $name $r"
	done < "${AB:-$P/results/ab1.txt}"
done
echo DONE

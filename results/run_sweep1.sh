# nextpnr option sweep on one netlist (WSL, detached): 8 seeds in parallel per variant
exec > /root/sweep1.log 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; D="$P/designs/${DESIGN:-multi_rv2}"; W=/root/gap/${DESIGN:-multi_rv2}
J=$W/${NETLIST:-yosys}.json
while IFS='|' read -r name opts; do
	[ -z "$name" ] && continue
	echo "== $name: $opts"
	bash "$S/pnr.sh" "$D" $J $W/sw_${NETLIST:-yosys}_$name "1 2 3 4 5 6 7 8" -- $opts | grep SUMMARY
done <<'V'
base|
router2|--router router2
tmgripup|--tmg-ripup
router2tmg|--router router2 --router2-tmg-ripup
opttiming|--opt-timing
tw20|--placer-heap-timingweight 20
tw40|--placer-heap-timingweight 40
critexp4|--placer-heap-critexp 4
sa|--placer sa
static|--placer static
packtiles|--pack-tiles
noctrlset|--placer-heap-no-ctrl-set
parref|--parallel-refine
V
echo DONE

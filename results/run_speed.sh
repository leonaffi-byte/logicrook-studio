# build-speed experiments (WSL, detached): threads per run, seeds in parallel; design multi_rv2, Yosys 0.33 netlist
exec > /root/speed.log 2>&1
P="$(cd "$(dirname "$0")/.." && pwd)"; S="$P/scripts"; D="$P/designs/multi_rv2"; W=/root/gap/multi_rv2
export NEXTPNR=/opt/ice40opt/bin/nextpnr-ice40.exp2
for t in 1 4 8; do echo "threads $t, 1 seed: $(bash "$S/pnr.sh" "$D" $W/yosys.json $W/sp_t$t "1" -- --threads $t | grep SUMMARY)"; done
for n in "1 2" "1 2 3 4" "1 2 3 4 5 6"; do echo "seeds [$n] parallel: $(bash "$S/pnr.sh" "$D" $W/yosys.json $W/sp_n$(echo $n | wc -w) "$n" | grep SUMMARY)"; done
grep -E "HeAP Placer Time|SA placement time|Router1 time" $W/sp_t1/s1.log $W/sp_t8/s1.log
echo DONE

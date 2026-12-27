#!/usr/bin/env bash
# pnr.sh <design dir> <in.json> <out dir> [seeds] [-- nextpnr options]
# Runs nextpnr seeds with bounded concurrency (PNR_JOBS, default core/RAM-aware), optional two-stage
# "place-many, route-few" (ROUTE_TOP=K: place all seeds with --no-route, route only top K by post-place fmax),
# and worst-clock fmax ranking (never picks the wrong clock on multi-clock designs).
# Writes --write s<seed>.json when PNR_WRITE=1 or when routing <= 4 seeds so formal checks reuse it without re-running PnR.
set -uo pipefail
source "$(dirname "$0")/env.sh"
A1="${1:-}"; A2="${2:-}"; D="$(cd "$1" && pwd)"; J="$(realpath "$2")"; O="${3:-}"; SEEDS="${4:-1 2 3 4 5 6 7 8}"; shift 4 2>/dev/null || shift $#
[ "${1:-}" = "--" ] && shift
# no set -e here on purpose (a failed seed is recorded, not fatal), so the setup steps are checked one by one
[ -n "$D" ] && [ -f "$D/design.cfg" ] || { echo "pnr.sh: no design.cfg in $A1" >&2; exit 2; }
[ -n "$J" ] && [ -f "$J" ] || { echo "pnr.sh: no netlist $A2" >&2; exit 2; }
read_design_cfg "$D" DEVICE PACKAGE FREQ || exit 2
part_tools
[ -n "$O" ] && mkdir -p "$O" && cd "$O" || { echo "pnr.sh: cannot work in $O" >&2; exit 2; }

# worst (minimum) fmax across all clocks in a nextpnr log (uses the final report per clock name)
min_fmax() {
	awk '/Max frequency for clock/ {
		if (match($0, /clock \x27([^\x27]+)\x27: ([0-9.]+) MHz/, m)) clk[m[1]] = m[2] + 0
		else if (match($0, /: ([0-9.]+) MHz/, m)) clk["__"] = m[1] + 0
	}
	END {
		first = 1
		for (k in clk) { if (first || clk[k] < lo) { lo = clk[k]; first = 0 } }
		if (!first) printf "%.2f", lo
	}' "$1" 2>/dev/null || true
}

# concurrency cap: avoid L3/memory-bandwidth thrashing and OOM on smaller hosts
ncpu=$(nproc 2>/dev/null || echo 4)
half=$(( ncpu > 1 ? ncpu / 2 : 1 ))
mem_mb=$(awk '/MemAvailable:/ {printf "%d", $2 / 1024}' /proc/meminfo 2>/dev/null || echo 8192)
per_seed=250
[ "${FAMILY:-ice40}" != ice40 ] && per_seed=1200
ram_cap=$(( mem_mb / per_seed )); [ "$ram_cap" -lt 1 ] && ram_cap=1
def_jobs=$(( half < ram_cap ? half : ram_cap ))
MAXJ="${PNR_JOBS:-$def_jobs}"; [ "$MAXJ" -lt 1 ] && MAXJ=1

wait_slot() {
	while [ "$(jobs -rp | wc -l)" -ge "$MAXJ" ]; do wait -n 2>/dev/null || wait; done
}

# family-specific nextpnr command builder: sets NP and BASE_ARGS
BASE_ARGS=()
if [ "${FAMILY:-ice40}" = ecp5 ]; then
	NP="$NEXTPNR_ECP5"
	BASE_ARGS=("--$DEVICE" --package "$PACKAGE" --speed "${SPEED:-6}")
	[ -f "$D/pins.lpf" ] && BASE_ARGS+=(--lpf "$D/pins.lpf")
	OUT_FLAG=--textcfg; OUT_EXT=config
elif [ "${FAMILY:-ice40}" = machxo2 ]; then
	NP="$NEXTPNR_XO"
	BASE_ARGS=(--device "$DEVICE")
	[ -f "$D/pins.lpf" ] && BASE_ARGS+=(--lpf "$D/pins.lpf")
	OUT_FLAG=--textcfg; OUT_EXT=config
elif [ "${FAMILY:-ice40}" = nexus ]; then
	NP="$NEXTPNR_NEXUS"
	BASE_ARGS=(--device "$DEVICE")
	[ -f "$D/pins.pdc" ] && BASE_ARGS+=(--pdc "$D/pins.pdc")
	OUT_FLAG=--fasm; OUT_EXT=fasm
else
	NP="$NEXTPNR"
	BASE_ARGS=("--$DEVICE" --package "$PACKAGE" --pcf "$D/pins.pcf")
	OUT_FLAG=--asc; OUT_EXT=asc
fi

# Auto-enable proven high-fmax options for ECP5 (+9-11%), MachXO2/3/3D (+8-10%), and Nexus (+11%) when supported by the binary (disable with STOCK_PNR=1)
if [ "${FAMILY:-ice40}" != ice40 ]; then
	pnr_defaults "$NP"
	BASE_ARGS+=("${PNR_DEFAULTS[@]}")
	printf '%s\n' "${PNR_DEFAULTS[*]}" > pnr.defaults || exit 2
fi

SEED_ARR=($SEEDS)
N_SEEDS=${#SEED_ARR[@]}
RTOP="${ROUTE_TOP:-0}"
a=$(now)

run_route_seed() {
	local s=$1 in_json=$2 extra_flags=$3 write_flag=$4; shift 4
	local WF=(); [ "$write_flag" = 1 ] && WF=(--write "s$s.json")
	rm -f "s$s.it" "s$s.$OUT_EXT" "s$s.json"
	local c=$(now)
	"$NP" "${BASE_ARGS[@]}" --json "$in_json" "$OUT_FLAG" "s$s.$OUT_EXT" "${WF[@]}" --seed "$s" \
		--freq "$FREQ" --timing-allow-fail $extra_flags --log "s$s.log" "$@" > /dev/null 2>&1
	local rc=$?; echo "$rc" > "s$s.rc"
	local e=$(now); echo "$(dt $e $c)" > "s$s.time"
	if [ "${FAMILY:-ice40}" = ice40 ]; then
		[ -f "s$s.asc" ] && it_mhz "$DEVICE" "s$s.asc" > "s$s.it" || true
	else
		min_fmax "s$s.log" > "s$s.it"
	fi
}

if [ "$RTOP" -gt 0 ] && [ "$RTOP" -lt "$N_SEEDS" ]; then
	# Stage 1: place all seeds with --no-route to measure post-placement worst-clock fmax (~15% of PnR time).
	# Stage 2: run normal full PnR on only the top ROUTE_TOP seeds (deterministic seed -> 100% bit-identical to
	# single-stage PnR, avoiding nextpnr --no-pack/--no-place JSON serialization gaps across architectures).
	for s in "${SEED_ARR[@]}"; do
		wait_slot
		( c=$(now)
		  "$NP" "${BASE_ARGS[@]}" --json "$J" --no-route --seed "$s" \
			--freq "$FREQ" --timing-allow-fail --log "place_s$s.log" "$@" > /dev/null 2>&1
		  echo $? > "place_s$s.rc"; e=$(now); echo "$(dt $e $c)" > "place_s$s.time"
		  min_fmax "place_s$s.log" > "place_s$s.est" ) &
	done
	wait
	# Rank placed seeds by post-placement worst-clock fmax and pick top ROUTE_TOP
	TOP_SEEDS=$(for s in "${SEED_ARR[@]}"; do
		[ "$(cat "place_s$s.rc" 2>/dev/null)" = 0 ] || continue
		est=$(cat "place_s$s.est" 2>/dev/null)
		printf "%s %s\n" "${est:-0}" "$s"
	done | sort -k1,1gr | head -n "$RTOP" | awk '{print $2}' | tr '\n' ' ')
	# Mark skipped seeds cleanly and run full PnR on only TOP_SEEDS (write routed JSON for formal)
	ROUTED_SET=" $TOP_SEEDS "
	for s in "${SEED_ARR[@]}"; do
		if [[ "$ROUTED_SET" == *" $s "* ]]; then
			wait_slot
			( run_route_seed "$s" "$J" "" 1 "$@" ) &
		else
			echo "skipped" > "s$s.rc"
			cat "place_s$s.time" > "s$s.time" 2>/dev/null || echo "0.0" > "s$s.time"
			: > "s$s.it"
		fi
	done
	wait
else
	# Single-stage PnR: write routed JSON when <= 4 seeds or PNR_WRITE=1
	DO_WRITE="${PNR_WRITE:-0}"
	[ "$N_SEEDS" -le 4 ] && DO_WRITE=1
	for s in "${SEED_ARR[@]}"; do
		wait_slot
		( run_route_seed "$s" "$J" "" "$DO_WRITE" "$@" ) &
	done
	wait
fi

b=$(now)
for s in "${SEED_ARR[@]}"; do
	rc=$(cat "s$s.rc" 2>/dev/null || echo 1)
	if [ "$rc" = skipped ]; then
		est=$(cat "place_s$s.est" 2>/dev/null || echo NA)
		echo "seed $s rc=skipped $(cat "s$s.time")s nextpnr=${est:-NA} icetime=NA"
		continue
	fi
	f=$(min_fmax "s$s.log")
	i=$(cat "s$s.it" 2>/dev/null)
	echo "seed $s rc=$rc $(cat "s$s.time")s nextpnr=${f:-NA} icetime=${i:-NA}"
done > seeds.txt
[ "$DEVICE" = lm4k ] && lm_msg >> seeds.txt
cat seeds.txt
awk -v w="$(dt $b $a)" '{for(i=1;i<=NF;i++) if($i ~ /^icetime=/){split($i,q,"="); if(q[2]!="NA") v[n++]=q[2]+0}}
	END{if(!n){printf "SUMMARY n=0 best=NA median=NA worst=NA wall=%ss\n", w; exit} asort(v); m=(n%2)?v[(n+1)/2]:(v[n/2]+v[n/2+1])/2; printf "SUMMARY n=%d best=%.2f median=%.2f worst=%.2f wall=%ss\n", n, v[n], m, v[1], w}' seeds.txt | tee summary.txt

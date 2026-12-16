#!/usr/bin/env bash
# formal_machxo.sh <design dir> <build dir>   (WSL) formal check of a build.sh result for FAMILY=machxo2: the kept nextpnr run is repeated with --write (the
# routed netlist; nextpnr is deterministic for a seed, the text configuration must come out identical), then equiv_machxo.sh proves the Yosys netlist and
# the bitstream equivalent. Needs the build's synthesis results (run_machxo.sh with KEEP=1). Prints "EQUIV PASS ..." or "EQUIV FAIL: ...".
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
PO_IN="${PNR_OPTS:-}"; PNR_OPTS=""; source "$D/design.cfg"
[ -z "$PO_IN" ] || PNR_OPTS="${PNR_OPTS:+$PNR_OPTS }$PO_IN"
read -r vi entry _ s _ < "$O/best.txt"
IFS=':' read -r y v se pe n <<< "$entry"
G=$(cat "$O/$vi/synth.txt"); F="$O/formal"; rm -rf "$F"; mkdir -p "$F"
ROUTED="$O/routed.json"
if [ ! -s "$ROUTED" ] || [ "${FORMAL_RERUN:-0}" = 1 ]; then
	LPF=(); [ -f "$D/pins.lpf" ] && LPF=(--lpf "$D/pins.lpf")
	( IFS=',' read -ra EV <<< "$pe"; PO=()
	  for e in "${EV[@]}"; do case "$e" in --*) PO+=("$e") ;; *) export "$e" ;; esac; done
	  pnr_defaults "$NEXTPNR_XO" "$O/$vi/seeds/pnr.defaults"
	  "$NEXTPNR_XO" --device $DEVICE "${LPF[@]}" "${PNR_DEFAULTS[@]}" --json "$G" --textcfg "$F/s$s.config" --write "$F/s$s.json" \
		--seed $s --freq $FREQ --timing-allow-fail ${PNR_OPTS:-} "${PO[@]}" --log "$F/s$s.log" > /dev/null 2>&1 ) || true
	if ! cmp -s "$F/s$s.config" "$O/design.config"; then echo "EQUIV FAIL: repeated run gave a different configuration"; exit 0; fi
	ROUTED="$F/s$s.json"
fi
bash "$ROOT/scripts/equiv_machxo.sh" "$D" "$G" "$ROUTED" "$O/design.bit" "$F/equiv"

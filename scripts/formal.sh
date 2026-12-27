#!/usr/bin/env bash
# formal.sh <design dir> <build dir>   (WSL) formal check of a build.sh result: the kept nextpnr run is repeated with
# --write (routed netlist; nextpnr is deterministic for a seed, the bitstream must come out identical), then
# equiv.sh proves the Yosys netlist and the bitstream equivalent. Prints "EQUIV PASS ..." or "EQUIV FAIL: ...".
set -euo pipefail
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
read_design_cfg "$D" TOP DEVICE PACKAGE FREQ
part_tools
read -r vi entry _ s _ < "$O/best.txt"
IFS=':' read -r y v se pe n <<< "$entry"
G=$(realpath "$(cat "$O/$vi/synth.txt")"); F="$O/formal"; rm -rf "$F"; mkdir -p "$F"
ROUTED="$O/routed.json"
if [ ! -s "$ROUTED" ] || [ "${FORMAL_RERUN:-0}" = 1 ]; then
	( cd "$F"; IFS=',' read -ra EV <<< "$pe"; PO=()
	  for e in "${EV[@]}"; do case "$e" in --*) PO+=("$e") ;; *) export "$e" ;; esac; done
	  "$NEXTPNR" --$DEVICE --package $PACKAGE --pcf "$D/pins.pcf" --json "$G" --asc "$F/s$s.asc" --write "$F/s$s.json" \
		--seed $s --freq $FREQ --timing-allow-fail ${PNR_OPTS:-} "${PO[@]}" --log "$F/s$s.log" > /dev/null 2>&1 ) || true
	if ! cmp -s "$F/s$s.asc" "$O/design.asc"; then echo "EQUIV FAIL: repeated run gave a different bitstream"; exit 0; fi
	ROUTED="$F/s$s.json"
fi
bash "${EQUIV_SH:-$ROOT/scripts/equiv.sh}" "$D" "$G" "$ROUTED" "$O/design.asc" "$F/equiv"

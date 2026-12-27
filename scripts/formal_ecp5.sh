#!/usr/bin/env bash
# formal_ecp5.sh <design dir> <build dir>   (WSL) ECP5 formal check of a build.sh result: the kept nextpnr run is repeated with
# --write (routed netlist; nextpnr is deterministic for a seed, the text configuration must come out identical), then
# equiv_ecp5.sh proves the Yosys netlist and the bitstream equivalent. Prints "EQUIV PASS ..." or "EQUIV FAIL: ...".
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
read_design_cfg "$D" TOP DEVICE PACKAGE FREQ
kept_run "$O" || exit 1
G=$(realpath "$(cat "$O/$vi/synth.txt")"); F="$O/formal"; rm -rf "$F"; mkdir -p "$F"
ROUTED="$O/routed.json"
if [ ! -s "$ROUTED" ] || [ "${FORMAL_RERUN:-0}" = 1 ]; then
	LPF=(); [ -f "$D/pins.lpf" ] && LPF=(--lpf "$D/pins.lpf")
	( cd "$F"; [ ${#KEPT_ENV[@]} = 0 ] || export "${KEPT_ENV[@]}"
	  pnr_defaults "$NEXTPNR_ECP5" "$O/$vi/seeds/pnr.defaults"
	  "$NEXTPNR_ECP5" --$DEVICE --package $PACKAGE --speed ${SPEED:-6} "${LPF[@]}" "${PNR_DEFAULTS[@]}" --json "$G" --textcfg "$F/s$s.config" --write "$F/s$s.json" \
		--seed $s --freq $FREQ --timing-allow-fail ${PNR_OPTS:-} ${KEPT_PO[@]+"${KEPT_PO[@]}"} --log "$F/s$s.log" > /dev/null 2>&1 ) || true
	if ! cmp -s "$F/s$s.config" "$O/design.config"; then echo "EQUIV FAIL: repeated run gave a different configuration"; exit 0; fi
	ROUTED="$F/s$s.json"
fi
bash "$ROOT/scripts/equiv_ecp5.sh" "$D" "$G" "$ROUTED" "$O/design.bit" "$F/equiv"

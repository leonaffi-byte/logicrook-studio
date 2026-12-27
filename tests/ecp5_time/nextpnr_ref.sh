#!/usr/bin/env bash
# nextpnr_ref.sh <design dir> <build dir>   (WSL) re-runs the seed build.sh kept, with nextpnr's detailed report and routed netlist:
# <build dir>/ref.report.json, ref.json, ref.log. Fails unless the text configuration comes out the same as design.config and packs to design.bit.
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/../../scripts/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
read_design_cfg "$D" DEVICE PACKAGE FREQ
read -r vi _ _ s _ < "$O/best.txt"
LPF=(); [ -f "$D/pins.lpf" ] && LPF=(--lpf "$D/pins.lpf")
J=$(cat "$O/$vi/synth.txt")
pnr_defaults "$NEXTPNR_ECP5" "$O/$vi/seeds/pnr.defaults"
"$NEXTPNR_ECP5" --$DEVICE --package $PACKAGE --speed ${SPEED:-6} "${LPF[@]}" "${PNR_DEFAULTS[@]}" --json "$J" --textcfg "$O/ref.config" --seed "$s" --freq $FREQ \
	--timing-allow-fail ${PNR_OPTS:-} --log "$O/ref.log" --report "$O/ref.report.json" --detailed-timing-report --write "$O/ref.json" > /dev/null 2>&1
cmp "$O/ref.config" "$O/design.config"
"$ECPPACK" "$O/ref.config" "$O/ref.bit" 2> /dev/null
cmp "$O/ref.bit" "$O/design.bit"
rm -f "$O/ref.bit" "$O/ref.config"

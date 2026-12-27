#!/usr/bin/env bash
# compare.sh <design dir> <build dir> [synth.json]   (WSL) the independent timer tools/machxo_time.py against nextpnr-machxo2, on the seed build.sh kept: nextpnr is run again
# with its detailed report (the text configuration must come out the same as design.config), the timer reads only the bitstream and its configuration. Prints fmax of both per
# clock and the comparison of every endpoint (endpoints.py). Works in <build dir>/tm.
set -euo pipefail
prlimit --core=1 --pid $$	# no crash dumps: "ulimit -c 0" does not stop the WSL crash handler
source "$(dirname "$0")/../../scripts/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
PNR_OPTS=""; read_design_cfg "$D" DEVICE FREQ
read -r vi entry _ s _ < "$O/best.txt"
IFS=':' read -r y v se pe n <<< "$entry"
J="${3:-$(cat "$O/$vi/synth.txt")}"
T="$O/tm"; mkdir -p "$T"
SP=${DEVICE#*-}; SP=${SP#*-}; SP=${SP:0:1}	# LCMXO2-2000HC-6TG100C: speed grade 6
pnr_defaults "$NEXTPNR_XO" "$O/$vi/seeds/pnr.defaults"
"$NEXTPNR_XO" --device "$DEVICE" --lpf "$D/pins.lpf" "${PNR_DEFAULTS[@]}" --json "$J" --textcfg "$T/ref.config" --seed "$s" --freq "$FREQ" --timing-allow-fail ${PNR_OPTS:-} --log "$T/ref.log" \
	--report "$T/ref.report.json" --detailed-timing-report --write "$T/ref.json" > /dev/null 2>&1 || true
cmp "$T/ref.config" "$O/design.config" || { echo "$(basename "$D"): repeated run gave a different configuration"; exit 1; }
python3 "$ROOT/tools/machxo_time.py" --config "$O/design.config" --speed "$SP" --json "$T/timer.json" "$O/design.bit" > "$T/timer.txt" 2> "$T/timer.err" || { echo "$(basename "$D"): timer failed: $(tail -1 "$T/timer.err")"; exit 1; }
python3 "$ROOT/tools/machxo_time.py" --config "$O/design.config" --speed "$SP" --model db "$O/design.bit" > "$T/timer_db.txt" 2>> "$T/timer.err" || true
np=$(grep "Max frequency for clock" "$T/ref.log" | tail -1 | sed 's/.*: \([0-9.]*\) MHz.*/\1/')
echo "$(basename "$D") nextpnr $np timer $(grep -m1 -oE '[0-9.]+ MHz' "$T/timer.txt" | head -1) db $(grep -m1 -oE '[0-9.]+ MHz' "$T/timer_db.txt" | head -1)"
python3 "$ROOT/tests/machxo_time/endpoints.py" "$T/ref.report.json" "$T/ref.json" "$T/timer.json" "$(basename "$D")"

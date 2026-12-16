#!/usr/bin/env bash
# formal_nexus.sh <design dir> <build dir>   (WSL) formal check of a build.sh result for FAMILY=nexus: equiv_nexus.sh on the kept seed, with the kept variant's netlist and
# nextpnr options (equiv_nexus.sh runs nextpnr again with --write, which must give the build's configuration). Prints "EQUIV PASS ..." or "EQUIV FAIL: ...";
# status 1 with "EQUIV FAIL: refused: ..." for what it does not model (tristate pads, cells without a model).
set -euo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
read -r vi entry _ s _ < "$O/best.txt"
IFS=':' read -r y v se pe n <<< "$entry"
export SYNTH_JSON="$(cat "$O/$vi/synth.txt")"
PO=""; IFS=',' read -ra EV <<< "$pe"
for e in ${EV[@]+"${EV[@]}"}; do case "$e" in --*) PO+=" $e" ;; ?*) export "$e" ;; esac; done
PNR_OPTS=""; source "$D/design.cfg"
export PNR_OPTS="${PNR_OPTS:-}$PO"
exec bash "$ROOT/scripts/equiv_nexus.sh" "$D" "$O"

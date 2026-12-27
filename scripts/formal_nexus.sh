#!/usr/bin/env bash
# formal_nexus.sh <design dir> <build dir>   (WSL) formal check of a build.sh result for FAMILY=nexus: equiv_nexus.sh on the kept seed, with the kept variant's netlist and
# nextpnr options (equiv_nexus.sh runs nextpnr again with --write, which must give the build's configuration). Prints "EQUIV PASS ..." or "EQUIV FAIL: ...";
# status 1 with "EQUIV FAIL: refused: ..." for what it does not model (tristate pads, cells without a model).
set -euo pipefail
prlimit --core=1 --pid $$
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="$(cd "$2" && pwd)"
kept_run "$O" || exit 1
export SYNTH_JSON="$(realpath "$(cat "$O/$vi/synth.txt")")"
[ ${#KEPT_ENV[@]} = 0 ] || export "${KEPT_ENV[@]}"
export PNR_KEPT="${KEPT_PO[*]-}"
exec bash "$ROOT/scripts/equiv_nexus.sh" "$D" "$O"

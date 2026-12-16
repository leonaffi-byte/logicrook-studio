#!/usr/bin/env bash
# run.sh [design ...]   (WSL) tests/hardip/run_one.sh on the hard IP test designs (default: all designs/hip_*), JOBS at a time (default 4, SEEDN 2 seeds each unless set),
# all result lines in <work>/results.txt. No design here is part of scripts/suite.sh's geometric mean (their references are in iceref/, not ice/).
set -uo pipefail
prlimit --core=1 --pid $$ 2> /dev/null	# ulimit -c 0 does not stop core dumps in WSL
H="$(cd "$(dirname "$0")" && pwd)"; ROOT="$H/../.."
W="${WORK:-/root/par/ice40-hardip/run}"; mkdir -p "$W"
[ $# = 0 ] && set -- $(cd "$ROOT/designs" && ls -d hip_*)
export SEEDN="${SEEDN:-2}"
printf '%s\n' "$@" | xargs -P "${JOBS:-4}" -I{} bash "$H/run_one.sh" {} "$W" > /dev/null 2>&1
for d in "$@"; do cat "$W/$d/result.txt" 2> /dev/null || echo "$d | no result"; done > "$W/results.txt"
wc -l "$W/results.txt"

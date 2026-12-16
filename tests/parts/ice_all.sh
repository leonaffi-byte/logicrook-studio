#!/usr/bin/env bash
# ice_all.sh [list file]   (Git Bash, valid iCEcube2 licence) ice_ref.sh on the part matrix designs, JOBS at a time (default 2). The list holds one design name per line;
# default: variants a and b of sold pairs, variant a of the others, as tests/parts/list_ice.txt written by gen_parts.py --ice. A design with a reference of its
# current source, or an ERROR.txt of it, is skipped unless FORCE=1. One line per design on stdout.
set -uo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; ROOT="$H/../.."
L="${1:-$H/list_ice.txt}"
one() {
	d="$1"; D="$ROOT/designs/$d"
	m="$(tr -d '\r' < "$D/part.v" | md5sum | cut -d' ' -f1)"
	if [ "${FORCE:-0}" != 1 ] && [ "$(cat "$D/iceref/source.md5" 2> /dev/null)" = "$m" ]; then echo "$d: have"; return; fi
	bash "$H/ice_ref.sh" "$d"
	# remember which source a refusal was for
	echo "$m" > "$D/iceref/source.md5"
}
export -f one; export H ROOT
tr -d '\r' < "$L" | xargs -P "${JOBS:-2}" -I{} bash -c 'one {}'

#!/usr/bin/env bash
# refresh_formal.sh <tag> [design ...]   (WSL) reruns the equivalence step of the formal check on a finished suite
# run (same bitstreams, /root/suite/<tag>), e.g. after a fix of the checker, and rewrites the "formal" column of
# results/scoreboard_<tag>.md. Designs run one after another (multi_rv2 needs ~4 GB).
set -uo pipefail
source "$(dirname "$0")/env.sh"
TAG="$1"; shift
O=/root/suite/$TAG; R="$ROOT/results/scoreboard_$TAG.md"
if [ $# = 0 ]; then set -- $(cd "$O" && ls -d */ | tr -d /); fi
for d in "$@"; do
	S="$O/$d"
	r=$(bash "$ROOT/scripts/equiv.sh" "$ROOT/designs/$d" "$(cat "$S/v0/synth.txt")" "$S"/formal/s*.json "$S/design.asc" \
		"$S/formal/equiv" 2>&1 | tail -1)
	echo "$r" > "$S/formal.txt"; echo "$d $r"
done
awk -F'|' -v O="$O" 'BEGIN{OFS="|"}
	/^\| [a-z]/ && NF >= 13 && $2 !~ /^ design / {d = $2; gsub(/ /, "", d); f = O "/" d "/formal.txt"; r = ""; getline r < f; close(f)
		$12 = (r ~ /^EQUIV PASS/) ? " pass " : " **FAIL** "} {print}' "$R" > "$R.tmp" && mv "$R.tmp" "$R"
grep -c "| pass |$" "$R"

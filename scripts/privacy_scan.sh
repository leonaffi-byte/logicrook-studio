#!/usr/bin/env bash
# privacy_scan.sh [-v]   before anything is published: every file that is in git or would be added (tracked files, and untracked files .gitignore does not hold back),
# searched for local paths and private words. Stages nothing. Words that are themselves private go in scripts/privacy_patterns.local (one extended regex per line, ignored
# by git, never committed). Also fails on iCEcube2 bitstreams, on the private files .gitignore must hold back, and on a tracked file that .gitignore names (ignoring a
# file does not untrack it). Prints what it finds and a last line; exit status 1 if it finds anything, 2 if it cannot run. -v also prints the size by top directory.
# Works in Git Bash and in WSL.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT" || exit 2
V=0; [ "${1:-}" = -v ] && V=1
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
git rev-parse --is-inside-work-tree > /dev/null 2>&1 || { echo "privacy scan: $ROOT is not a git work tree"; exit 2; }
# tracked files (less those deleted in the work tree) and untracked files that are not ignored; -z so that no name is quoted or split
git ls-files -z --cached > "$T/tracked0" 2> "$T/err" || { echo "git ls-files failed: $(tail -1 "$T/err")"; exit 2; }
git ls-files -z --others --exclude-standard > "$T/new0" 2> "$T/err" || { echo "git ls-files failed: $(tail -1 "$T/err")"; exit 2; }
git ls-files -z --deleted > "$T/deleted0" 2> /dev/null || : > "$T/deleted0"
tr '\0' '\n' < "$T/deleted0" | LC_ALL=C sort -u > "$T/deleted"
cat "$T/tracked0" "$T/new0" | tr '\0' '\n' | LC_ALL=C sort -u | LC_ALL=C comm -23 - "$T/deleted" > "$T/files"
[ -s "$T/files" ] || { echo "privacy scan: git ls-files listed nothing"; exit 2; }
bad=0
git ls-files -ci --exclude-standard > "$T/ignored_tracked" 2> /dev/null || true
if [ -s "$T/ignored_tracked" ]; then
	bad=1; echo "tracked although .gitignore names them ($(wc -l < "$T/ignored_tracked") files; git rm --cached them): $(head -5 "$T/ignored_tracked" | tr '\n' ' ')"
fi
PATTERNS='/mnt/c/|C:\\|C:/|[Cc]:\\[Uu]sers|/home/[a-z]|/Users/[a-zA-Z]|AppData|[/\]Downloads|scratchpad'
if [ -f scripts/privacy_patterns.local ]; then
    local_patterns="$(grep -v '^$' scripts/privacy_patterns.local | paste -sd'|' -)"
    if [ -n "$local_patterns" ]; then PATTERNS="$PATTERNS|$local_patterns"; fi
fi
# Remove just the matched language tokens, never a whole line containing
# another hit. Keep Yosys API identifiers, system env keys and vendor defaults.
# The original grep already applies local expressions. Test those separately
# after filtering, so an explicit private pattern is never masked.
clean_tokens() {
    sed -E 's#([Cc]:[/\\]+(lscc|intelFPGA|Windows|Program Files|My Boards|O.Brien)|https://ww1\.microchip\.com/downloads/|\$env:LOCALAPPDATA|scratchpad -|scratchpad_(get|set)_[a-z]+|scratchpad\.count|scratchpad (key|flag)|/mnt/c/O.Brien|"(LOCAL)?APPDATA"|%LOCALAPPDATA%)##g'
}
tr '\n' '\0' < "$T/files" | xargs -0 grep -I -n -i -E "$PATTERNS" 2> "$T/read-errors" \
    | grep -v -E '^(scripts/privacy_scan\.sh|\.gitignore):' > "$T/candidates"
[ ! -s "$T/read-errors" ] || { echo "privacy scan: could not read all candidate files"; exit 2; }
clean_tokens < "$T/candidates" | grep -i -E "$PATTERNS" > "$T/hits"
if [ -s scripts/privacy_patterns.local ]; then
    grep -v '^$' scripts/privacy_patterns.local > "$T/local"
    grep -i -E -f "$T/local" "$T/candidates" >> "$T/hits"
fi
if [ -s "$T/hits" ]; then
	bad=1
	echo "local paths or private words in $(cut -d: -f1 "$T/hits" | sort -u | wc -l) files:"
	cut -c1-180 "$T/hits" | head -60
fi
for pat in 'designs/.*/ice(ref)?/bitmap\.bin' '(^|/)PLAN[^/]*\.md$' '(^|/)(GOAL|AGENT_GUIDE|HANDOFF|STATUS)\.md$' 'scripts/env\.local\.sh' 'synplify\.vm$' '(^|/)build_log\.txt$' '\.srr$'; do
	if grep -q -E "$pat" "$T/files"; then
		bad=1; echo "in git or would be added: $(grep -c -E "$pat" "$T/files") files matching $pat: $(grep -m3 -E "$pat" "$T/files" | tr '\n' ' ')"
	fi
done
n=$(wc -l < "$T/files")
if [ $V = 1 ]; then
	tr '\n' '\0' < "$T/files" | xargs -0 stat -c '%s %n' > "$T/sizes"
	awk '{f = $2; for (i = 3; i <= NF; i++) f = f " " $i; split(f, a, "/"); k = a[1]; s[k] += $1; c[k]++; t += $1} END {for (k in s) printf "%9.2f MB %6d files  %s\n", s[k] / 1e6, c[k], k; printf "%9.2f MB total\n", t / 1e6}' "$T/sizes" | sort -rn
	sort -rn "$T/sizes" | head -5 | awk '{printf "largest: %d bytes %s\n", $1, $2}'
fi
if [ $bad = 0 ]; then echo "privacy scan: nothing found in $n files"; exit 0; fi
echo "privacy scan: FOUND something in $n files, see above"; exit 1

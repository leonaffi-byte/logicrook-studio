#!/usr/bin/env bash
# test_table.sh   lib/devices.tsv is read and enforced: every family in it, each blocked device refused with its reason, broken tables refused, and the rows' claims
# point to files that exist. No synthesis. Prints FAIL lines and one last line.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; F=(python3 "$ROOT/bin/fpgaflow"); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
"${F[@]}" devices > "$T/all.txt" || fail "devices: exit status $?"
for fam in iCE40 ECP5 MachXO MachXO2 MachXO3 MachXO3D CrossLink-NX Certus-NX CertusPro-NX MachXO5-NX MachXO4 LatticeXP2 LatticeECP2 LatticeECP3 CrossLink Avant Certus-N2; do
	grep -q "^$fam " "$T/all.txt" || fail "family $fam is not in the table"
done
# every blocked device: refused, exit status 2, its reason printed, nothing written
TAB="$ROOT/lib/devices.tsv"
n=0
while IFS=$'\t' read -r family device a b c d e f g h status rest; do
	case "$family" in "#"*|family|"") continue ;; esac
	[ "$status" = blocked ] || continue
	n=$((n + 1))
	why=$(awk -F'\t' -v d="$device" '$2 == d {print $17}' "$TAB")
	o=$("${F[@]}" build /nonexistent.v --device "$device" -o "$T/b" 2>&1); r=$?
	[ $r = 2 ] || fail "$device: exit status $r, expected 2"
	case "$o" in *"is blocked"*"$why"*) ;; *) fail "$device: reason not printed: $o" ;; esac
	[ -e "$T/b" ] && fail "$device: wrote a build directory"
done < "$TAB"
[ "$n" -gt 5 ] || fail "only $n blocked rows"
# a part number finds its row
for p in "LCMXO256C-3T100C blocked" "LCMXO2280C-3T100C blocked" "LFXP2-8E-5QN208C blocked" "ice65l04 blocked"; do
	set -- $p
	o=$("${F[@]}" build /nonexistent.v --device "$1" 2>&1); [ $? = 2 ] && case "$o" in *"is blocked"*) ;; *) fail "$1: $o" ;; esac
done
"${F[@]}" build /nonexistent.v --device nosuchpart > /dev/null 2>&1; [ $? = 2 ] || fail "unknown device: exit status not 2"
# broken tables
H=$(grep -m1 '^family' "$TAB")
bad() {	# bad <name> <row>
	printf '%s\n%b\n' "$H" "$2" > "$T/t.tsv"
	FPGAFLOW_TABLE="$T/t.tsv" "${F[@]}" devices > /dev/null 2>&1; [ $? = 2 ] || fail "table $1: accepted"
}
bad "with a short row" 'iCE40\tx'
bad "with an unknown status" 'F\tD\t-\t-\t-\t-\t-\t-\t-\t-\tgreat\tyes\tyes\tyes\tyes\t-\t-\t-\t-'
bad "blocked without a reason" 'F\tD\t-\t-\t-\t-\t-\t-\t-\t-\tblocked\tno\tno\tno\tno\t-\t-\t-\t-'
bad "with a bad build column" 'F\tD\t-\t-\t-\t-\t-\t-\t-\t-\tchecked\tmaybe\tyes\tyes\tyes\t-\t-\t-\t-'
FPGAFLOW_TABLE="$T/none.tsv" "${F[@]}" devices > /dev/null 2>&1; [ $? = 2 ] || fail "missing table: accepted"
# the evidence a row names
awk -F'\t' '!/^#/ && $1 != "family" {n = split($19, a, ","); for (i = 1; i <= n; i++) if (a[i] ~ /^results\//) print a[i]}' "$TAB" | sort -u | while read -r f; do
	[ -f "$ROOT/$f" ] || echo "FAIL evidence file $f is not there"
done > "$T/ev.txt"
if [ -s "$T/ev.txt" ]; then cat "$T/ev.txt"; fails=$((fails + 1)); fi
if [ $fails = 0 ]; then echo "table: $n blocked devices refused, broken tables refused"; exit 0; fi
echo "table: $fails failures"; exit 1

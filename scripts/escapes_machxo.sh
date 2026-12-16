#!/usr/bin/env bash
# escapes_machxo.sh <output file> <design kind place ...>   (WSL) explains planted errors that check_machxo.sh let through
# (results/machxo_mutants.txt, lines ESCAPED). Each triple is planted again as run_mutants_machxo.sh does, and compared with the
# unchanged design at three levels: the config line changed; the decompiled netlist (same = the setting has no effect on anything
# the decompiler connects); the bitstream's own output trace, also in the output bits the RTL leaves unknown (same = no effect
# reached an output under this stimulus; different only in unknown bits = the check's comparison masked it). A triple with a
# different netlist and the same trace is not proven equivalent. RUN: run_machxo.sh tag (default machxo_build), JOBS default 2.
# The output file appears only if every triple gave a complete line; otherwise it is absent and the exit status is 1.
set -uo pipefail
ulimit -c 0
source "$(dirname "$0")/env.sh"
OUT="$1"; shift
RUN="${RUN:-machxo_build}"; B=/root/par/machxo-nexus/run/$RUN; W=/root/par/machxo-nexus/escapes/$RUN
JOBS="${JOBS:-2}"
[ $(($# % 3)) = 0 ] && [ $# -gt 0 ] || { echo "escapes_machxo.sh: need <design kind place> triples" >&2; exit 2; }
NT=$(($# / 3))
rm -f "$OUT" "$OUT.tmp"; rm -rf "$W"; mkdir -p "$W"
base() {	# the unchanged design, once
	local d="$1"
	local b="$W/$d/base"
	mkdir -p "$b"; cp "$B/$d/design.config" "$B/$d/design.bit" "$b/" || return 1
	bash "$ROOT/scripts/check_machxo.sh" "$ROOT/designs/$d" "$b/design.bit" "$b/check" > "$b/out" 2>&1
	echo "$d base | $(tail -1 "$b/out" | cut -c1-90)"
	grep -q "^CHECK PASS" "$b/out" && [ -s "$b/check/gate/trace.txt" ]
}
one() {
	local d="$1" k="$2" n="$3"
	local m="$W/$d/$k.$n"
	local b="$W/$d/base"
	mkdir -p "$m"
	python3 "$ROOT/scripts/mutate_machxo.py" "$k" "$B/$d/design.config" "$m/design.config" "$n" || return 1
	local line; line=$(diff "$B/$d/design.config" "$m/design.config" | grep '^[<>]' | head -2 | sed 's/^. //' | tr '\n' ';')
	local tile; tile=$(python3 - "$B/$d/design.config" "$m/design.config" <<-'P'
		import sys
		a, b = [open(f).read().split("\n") for f in sys.argv[1:3]]
		t = ""
		for x, y in zip(a, b):
		 if x.startswith("."):
		  t = x
		 if x != y:
		  print(t)
		  break
		P
	)
	"$ECPPACK" "$m/design.config" "$m/design.bit" > /dev/null 2>&1 || return 1
	local same=differs; cmp -s "$m/design.bit" "$B/$d/design.bit" && same=identical
	local r; r=$(bash "$ROOT/scripts/check_machxo.sh" "$ROOT/designs/$d" "$m/design.bit" "$m/check" 2>&1 | tail -1 | cut -c1-60)
	[ -s "$m/check/gate/trace.txt" ] || { echo "$d $k $n NO TRACE: $r"; return 1; }
	# the netlist with the paths of the work directory taken out
	local dn; dn=$(diff <(sed "s|$b/check|X|g" "$b/check/gate/gate_raw.v") <(sed "s|$m/check|X|g" "$m/check/gate/gate_raw.v"))
	local nd; nd=$(printf '%s\n' "$dn" | grep -c '^[<>]')
	local changed; changed=$(printf '%s\n' "$dn" | grep '^>' | head -3 | cut -c1-110 | tr '\n' ';')
	local tr; tr=$(python3 - "$b/check/gate/trace.txt" "$m/check/gate/trace.txt" "$b/check/rtl/trace.txt" <<-'P'
		import sys
		ga, gm, rt = [[l.split() for l in open(f)] for f in sys.argv[1:4]]
		cyc = known = 0
		first = None
		for x, y, z in zip(ga, gm, rt):
		 if x[1:] != y[1:]:
		  cyc += 1
		  first = first if first is not None else x[0]
		  if any(p != q and r in "01" for p, q, r in zip("".join(x[1:]), "".join(y[1:]), "".join(z[1:]))):
		   known += 1
		print(f"trace differs in {cyc} of {len(ga)} cycles, {known} of them in bits the RTL knows, first at {first}")
		P
	) || return 1
	[ -n "$tr" ] || return 1
	echo "$d $k $n | $r | bitstream $same | netlist lines differ: $nd | $tr | $tile | $line | $changed"
	rm -rf "$m"
}
# run a function in the background within JOBS, remembering failures
FAILS="$W/fails"; : > "$FAILS"
bg() { while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done; ( "$@" || echo "$*" >> "$FAILS" ) & }
{
	seen=""
	args=("$@")
	for ((i = 0; i < ${#args[@]}; i += 3)); do
		d="${args[i]}"
		case " $seen " in *" $d "*) ;; *) seen="$seen $d"; bg base "$d" ;; esac
	done
	wait
	if [ -s "$FAILS" ]; then echo "an unchanged design did not pass"; else
		for ((i = 0; i < ${#args[@]}; i += 3)); do bg one "${args[i]}" "${args[i + 1]}" "${args[i + 2]}"; done
		wait
	fi
} | tee "$OUT.tmp"
ok=$(grep -c "netlist lines differ: .* trace differs in " "$OUT.tmp")
if [ -s "$FAILS" ] || [ "$ok" != "$NT" ]; then
	echo "escapes_machxo.sh: FAILED: $ok of $NT triples complete; failures: $(tr '\n' ';' < "$FAILS")" >&2
	rm -f "$OUT.tmp"
	exit 1
fi
mv "$OUT.tmp" "$OUT"
rm -rf "$W"

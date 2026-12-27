#!/usr/bin/env bash
# build.sh <design dir> [out dir]   open-flow build (WSL): syntheses, nextpnr runs in parallel, the fastest kept, icepack.
# PORTFOLIO: entries separated by ";", each "yosys binary:synth.sh variant:synthesis env:nextpnr args:runs" (lists
#   separated by ","; synthesis env VAR=VAL; nextpnr args are options (--opt or --opt=value) or VAR=VAL env;
#   runs = number of nextpnr seeds of the entry). Entries with the same synthesis
#   share it; the runs of an entry use seeds SEED0+1 .. SEED0+runs. The default was chosen
#   on the suite from per-seed results of every (synthesis, nextpnr mode) pair (scripts/sweep.sh, portfolio3.py).
#   PORTFOLIO="" builds SYNTH/YOSYS alone with SEEDS.
# Env: SEEDN (seeds of the default portfolio; default 8, ECP5/MachXO2/Nexus 4), SEED0 (default 0), SEEDS (with PORTFOLIO=""), NEXTPNR, PNR_OPTS (extra nextpnr options for every run),
#   SYN_CACHE (synthesis cache directory, default ~/.cache/ice40opt/syn; "" turns it off), LARGE_SRC, YOSYS_LARGE.
# Output: <out>/design.bin, design.asc, best.txt (entry, seed, MHz by icetime), best.log, seeds.txt, summary.txt,
#   times.txt (ECP5, MachXO2/3: design.config and design.bit; MachXO2/3 also design.jed, the flash file)
set -euo pipefail
source "$(dirname "$0")/env.sh"
D="$(cd "$1" && pwd)"; O="${2:-$D/build}"; mkdir -p "$O"
read_design_cfg "$D" TOP DEVICE PACKAGE SRCS
part_tools
# Yosys 0.70 synthesises large designs 2-2.5x faster (results/ab_yosys070.txt), but with CMP_TREE the CPUs lose 5-10 %
# fmax against 0.33 (final3 vs ab_cmptree32): opt-in, LARGE_SRC=<bytes> uses it when the sources exceed that size.
src=0; for f in "${SRC_PATHS[@]}"; do [ -f "$f" ] && src=$((src + $(stat -c %s "$f"))); done
YD=yosys; [ -n "${LARGE_SRC:-}" ] && [ "$src" -gt "$LARGE_SRC" ] && [ -x "${YOSYS_LARGE:-/opt/yosys-new/bin/yosys}" ] && YD="${YOSYS_LARGE:-/opt/yosys-new/bin/yosys}"
DEFAULT_PF="$YD:abc9:ADDSUB1=1,CMP_TREE=4,SHIFTNEG=1:--lut-cascade,--lut-cascade-crit=0.6,--router1-visit-factor=1.2,--router1-ripup-penalty=4,--carry-absorb-multi,--lut-ff-copy:${SEEDN:-8}"
# ECP5: upstream synth_ecp5, 4 seeds - abc9, CMP_TREE, ADDSUB1 and a 2+2 portfolio are all within seed noise there
# (results/ecp5_check.md, A/B), and our nextpnr options are iCE40 only
[ "${FAMILY:-ice40}" = ecp5 ] && DEFAULT_PF="$YD:yosys:::${SEEDN:-4}"
# MachXO2/3/3D, Nexus: Yosys 0.70 synth_lattice (the family: YFAM in design.cfg), upstream nextpnr, 4 seeds
case "${FAMILY:-ice40}" in machxo2) DEFAULT_PF="$YOSYS_LATTICE:yosys:::${SEEDN:-4}" ;; nexus) DEFAULT_PF="$YOSYS_NEXUS:yosys:::${SEEDN:-4}" ;; esac
P="${PORTFOLIO-$DEFAULT_PF}"
if [ -z "$P" ]; then S=(${SEEDS:-1 2 3 4}); P="$YOSYS:${SYNTH:-yosys}:::${#S[@]}"; SEED0=$(( ${S[0]} - 1 )); fi
IFS=';' read -ra ENTRIES <<< "$P"
T0=$(now)
declare -A SYN_OF   # synthesis key -> directory
# a netlist left from an earlier build must never be routed if this synthesis fails. nextpnr runs in v*, and can take a word of PNR_OPTS as the name of a script
# there, so nothing that came with a project may stay in it
rm -rf "$O"/syn[0-9] "$O"/syn[0-9][0-9] "$O"/v[0-9] "$O"/v[0-9][0-9]
SYN_PIDS=()
k=0
for i in "${!ENTRIES[@]}"; do
	IFS=':' read -r y v se pe n <<< "${ENTRIES[$i]}"
	key="$y:$v:$se"
	if [ -z "${SYN_OF[$key]:-}" ]; then
		SYN_OF[$key]="$O/syn$k"; mkdir -p "$O/syn$k"
		( IFS=',' read -ra EV <<< "$se"; [ ${#EV[@]} -gt 0 ] && export "${EV[@]}"
		  # cache: same Yosys, variant, settings, sources, firmware, scripts and family cell libraries -> the stored netlist (SYN_CACHE="": off). Yosys by its binary and
		  # its Lattice library, not its version string: a patched build reports the same version
		  C="${SYN_CACHE-${HOME:-/root}/.cache/ice40opt/syn}"; sk=""
		  if [ -n "$C" ]; then
			yb=$(realpath "$(command -v "$y" || echo "$y")")
			sk=$( { printf 'syn-v2\0%s\0%s\0' "$D" "$v"; "$y" -V; sha256sum "$yb"
				cat "$(dirname "$yb")"/../share/yosys/{ice40,ecp5,lattice}/* 2> /dev/null | sha256sum
				env | grep -E '^(ALU_LUT|ADDSUB1|CMP2LOGIC|FFCONST|CMP_TREE|SHIFTNEG|SYNTH_EXTRA|SERIES|XO_LATCH)=' | sort || true
				# Match output directories relative to this project. An absolute
				# */build/* exclusion loses every source of build/design.
				( cd "$D" && sha256sum -- design.cfg "${SRC_FILES[@]}" && find . \( -path './build' -o -path './.fpgaflow' \) -prune -o \
					-type f ! -name '*.pcf' ! -name '*.lpf' ! -name '*.pdc' -print0 | sort -z | xargs -0 -r sha256sum ) || exit 1
				sha256sum "$ROOT/scripts/synth.sh" "$ROOT"/lib/yosys/* "$ROOT"/lib/fw/* "$ROOT"/lib/ecp5/* "$ROOT"/lib/machxo/* "$ROOT"/lib/nexus/* 2>/dev/null; } | sha256sum | cut -c1-32)
		  fi
		  if [ -n "$sk" ] && [ -f "$C/$sk.json" ] && [ -s "$C/$sk.sha256" ] \
			&& cp "$C/$sk.json" "$O/syn$k/pending.json" \
			&& [ "$(sha256sum < "$O/syn$k/pending.json" | cut -c1-64)" = "$(cat "$C/$sk.sha256")" ]; then
			mv "$O/syn$k/pending.json" "$O/syn$k/design.json"
			echo "$C/$sk.json" > "$O/syn$k/cached"
		  else YOSYS=$y bash "$ROOT/scripts/synth.sh" "$D" "$O/syn$k/design.json" "$v"
			# (an if, not "[ ] &&": the subshell's exit status is the synthesis's, checked below)
			if [ -n "$sk" ]; then
				tmp="$C/$sk.$BASHPID.tmp"
				{ mkdir -p "$C" && cp "$O/syn$k/design.json" "$tmp.json" \
					&& sha256sum < "$O/syn$k/design.json" | cut -c1-64 > "$tmp.sha256" \
					&& mv "$tmp.json" "$C/$sk.json" && mv "$tmp.sha256" "$C/$sk.sha256"; } \
					|| echo "synthesis cache not written: $C" >&2
			fi; fi ) &
		SYN_PIDS+=("$!")
		k=$((k + 1))
	fi
done
syn_fail=0
for pid in "${SYN_PIDS[@]}"; do wait "$pid" || syn_fail=$((syn_fail + 1)); done
[ "$syn_fail" = 0 ] || { echo "synthesis failed ($syn_fail of ${#SYN_PIDS[@]} runs), nothing placed and routed"; exit 1; }
for d in "${SYN_OF[@]}"; do [ -s "$d/design.json" ] || { echo "synthesis wrote no netlist $d/design.json, nothing placed and routed"; exit 1; }; done
T1=$(now)
for i in "${!ENTRIES[@]}"; do
	IFS=':' read -r y v se pe n <<< "${ENTRIES[$i]}"
	seeds=""; for j in $(seq 1 "${n:-1}"); do seeds="$seeds $(( ${SEED0:-0} + j ))"; done
	mkdir -p "$O/v$i"; echo "${SYN_OF[$y:$v:$se]}/design.json" > "$O/v$i/synth.txt"
	( IFS=',' read -ra EV <<< "$pe"; PO=()
	  for e in "${EV[@]}"; do case "$e" in --*) PO+=("$e") ;; *) export "$e" ;; esac; done
	  CFG_PO=(); [ -n "${PNR_OPTS:-}" ] && read -ra CFG_PO <<< "$PNR_OPTS"
	  bash "$ROOT/scripts/pnr.sh" "$D" "${SYN_OF[$y:$v:$se]}/design.json" "$O/v$i/seeds" "${seeds# }" -- "${CFG_PO[@]}" \
		"${PO[@]}" > "$O/v$i/seeds.txt" ) &
done
wait
T2=$(now)
for i in "${!ENTRIES[@]}"; do grep '^seed' "$O/v$i/seeds.txt" | sed "s|^|v$i ${ENTRIES[$i]} |"; done > "$O/seeds.txt"
best=$(grep 'rc=0' "$O/seeds.txt" | grep -v 'icetime=NA' | awk '{for (i = 1; i <= NF; i++) if ($i ~ /^icetime=/) {split($i, q, "="); print q[2], $0}}' | sort -g | tail -1 | cut -d' ' -f2- || true)
# no seed with a timed path (nextpnr gives no fmax for a design without registers, or without paths between them, e.g. one whose
# only clocked cell is a block RAM): the first seed placed and routed
[ -n "$best" ] || best=$(grep 'rc=0' "$O/seeds.txt" | head -1 || true)
[ -n "$best" ] || { cat "$O/seeds.txt"; echo "no seed placed and routed"; exit 1; }
vi=$(echo "$best" | awk '{print $1}'); s=$(echo "$best" | awk '{print $4}')
cp "$O/$vi/seeds/s$s.log" "$O/best.log"
# preserve winning routed netlist when pnr.sh wrote it (avoids re-running nextpnr from scratch in formal checks)
[ -s "$O/$vi/seeds/s$s.json" ] && cp "$O/$vi/seeds/s$s.json" "$O/routed.json"
if [ "${FAMILY:-ice40}" = ecp5 ]; then cp "$O/$vi/seeds/s$s.config" "$O/design.config"; "$ECPPACK" "$O/design.config" "$O/design.bit"
elif [ "${FAMILY:-ice40}" = machxo2 ]; then cp "$O/$vi/seeds/s$s.config" "$O/design.config"
	# compressed unless SYSCONFIG COMPRESS_CONFIG=OFF, as the vendor flow does: uncompressed, a bitstream does not fit the configuration flash
	z=--compress; grep -q '^\.sysconfig COMPRESS_CONFIG OFF' "$O/design.config" && z=""
	# the usercode (LPF USERCODE, written by nextpnr as .sysconfig USERCODE): ecppack takes it as an option
	uc=$(sed -n 's/^\.sysconfig USERCODE \(0x[0-9A-Fa-f]*\).*/\1/p' "$O/design.config" | head -1)
	"$ECPPACK" $z ${uc:+--usercode $((uc))} "$O/design.config" "$O/design.bit"
	# CONFIG_SECURE=ON: the security command in the stream (ecppack has no option for it)
	grep -q '^\.sysconfig CONFIG_SECURE ON' "$O/design.config" && python3 "$ROOT/tools/machxo_jed.py" --secure "$O/design.bit"
	# the flash file, design.jed (tools/machxo_jed.py); a die whose flash layout is not measured yet gets none, with the reason. The
	# vendor flow's flash file holds the compressed stream whatever COMPRESS_CONFIG says (its fuses are the same either way)
	jb="$O/design.bit"
	if [ -z "$z" ]; then "$ECPPACK" --compress ${uc:+--usercode $((uc))} "$O/design.config" "$O/jed.bit"; jb="$O/jed.bit"; fi
	python3 "$ROOT/tools/machxo_jed.py" "$jb" "$O/design.jed" --config "$O/design.config" --package "${PACKAGE:-}" \
		--name "$(basename "$D")" 2> "$O/jed.err" || echo "no flash file (design.jed): $(tail -1 "$O/jed.err")"
elif [ "${FAMILY:-ice40}" = nexus ]; then cp "$O/$vi/seeds/s$s.fasm" "$O/design.fasm"; "$PRJOXIDE" pack "$O/design.fasm" "$O/design.bit"
else cp "$O/$vi/seeds/s$s.asc" "$O/design.asc"; "$ICEPACK" "$O/design.asc" "$O/design.bin"; fi
# ECP5: the independent timer on the kept seed (writes timing.json too so fpgaflow reuses it without decoding twice)
if [ "${FAMILY:-ice40}" = ecp5 ] && [ "${FPGAFLOW_DEFER_TIMER:-0}" != 1 ]; then python3 "$ROOT/tools/ecp5_time.py" --mhz --speed "${SPEED:-6}" --config "$O/design.config" --json "$O/timing.json" "$O/design.bit" 2> "$O/timer.err" > "$O/timer.txt" || echo "timer failed, see $O/timer.err"; fi
echo "$best" > "$O/best.txt"
awk '{for(i=1;i<=NF;i++) if($i ~ /^icetime=/){split($i,q,"="); if(q[2]!="NA") v[n++]=q[2]+0}}
	END{if(!n){print "SUMMARY n=0 best=NA median=NA worst=NA"; exit} asort(v); m=(n%2)?v[(n+1)/2]:(v[n/2]+v[n/2+1])/2; printf "SUMMARY n=%d best=%.2f median=%.2f worst=%.2f\n", n, v[n], m, v[1]}' \
	"$O/seeds.txt" > "$O/summary.txt"
printf "synthesis %ss\nplace and route %ss (%s)\ntotal %ss\n" "$(dt $T1 $T0)" "$(dt $T2 $T1)" "$P" "$(dt $(now) $T0)" \
	| tee "$O/times.txt"
part_cap_warn "$O/best.log" | tee -a "$O/best.txt" "$O/summary.txt"
[ "${DEVICE:-}" = lm4k ] && lm_msg | tee -a "$O/best.txt" "$O/summary.txt" "$O/times.txt"
cat "$O/best.txt"

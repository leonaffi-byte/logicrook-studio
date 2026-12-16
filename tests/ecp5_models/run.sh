#!/usr/bin/env bash
# run.sh [-m] [-f] [-p] [-j jobs] <work dir> [case regex]   (WSL) ECP5 model tests: every case in cases.txt is built with one nextpnr
# seed (scripts/build.sh) and must pass the functional check (scripts/check.sh), with -f also the formal check
# (scripts/formal_ecp5.sh); with -m every planted error of the case (scripts/mutate_ecp5.py) must fail check.sh, and with -f also the
# formal check. A case line: name, source, macros for params.vh (NAME=VALUE, comma separated), what Yosys must have
# made of it (cell.parameter=value, comma separated, "-": nothing), planted errors (comma separated, kinds of mutate_ecp5.py, "-": none,
# "checkfails": the check must fail with "not modelled", "checkdiffers": with a difference). <source>.pre: Yosys commands run before synthesis. -p deletes each case's work files once its line is printed. Prints one line per case.
set -uo pipefail
prlimit --core=1 --pid $$	# no crash dumps: ecppack aborts on a broken configuration, and "ulimit -c 0" does not stop the WSL crash handler
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../.."
source "$ROOT/scripts/env.sh"
MUT=0; FORMAL=0; JOBS=4; PRUNE=0
while [ "${1#-}" != "${1:-}" ]; do case "$1" in -m) MUT=1 ;; -f) FORMAL=1 ;; -p) PRUNE=1 ;; -j) JOBS=$2; shift ;; esac; shift; done
W="$(realpath -m "${1:?work dir}")"; RE="${2:-.}"; mkdir -p "$W"
IODB="${IODB:-/root/lattice/prjtrellis/database/ECP5/LFE5U-25F/iodb.json}"
one() {
	local name=$1 src=$2 macros=$3 expect=$4 muts=$5
	local C="$W/$name" D="$W/$name/d" B="$W/$name/b" res=""
	rm -rf "$C"; mkdir -p "$D"
	cp "$HERE/$src" "$D/"
	local srcs="params.vh $src"
	if grep -q mult18_bus "$HERE/$src"; then cp "$HERE/mult18_bus.v" "$D/"; srcs="$srcs mult18_bus.v"; fi
	: > "$D/params.vh"
	if [ "$macros" != - ]; then
		IFS=',' read -ra M <<< "$macros"
		for x in "${M[@]}"; do echo "\`define ${x%%=*} ${x#*=}" >> "$D/params.vh"; done
	fi
	printf 'TOP=top\nFREQ=25\nSRCS="%s"\nCLK=clk\nFAMILY=ecp5\nDEVICE=25k\nPACKAGE=CABGA256\nSPEED=6\nCHECK_RST=1\n' "$srcs" > "$D/design.cfg"
	[ -f "$HERE/$src.pre" ] && echo "YOSYS_PRE='$(cat "$HERE/$src.pre")'" >> "$D/design.cfg"
	( cd "$D" && yosys -q -p "read_verilog $srcs; hierarchy -top top; proc; write_json ports.json" > /dev/null 2>&1 &&
		python3 "$ROOT/scripts/ecp5_pins.py" ports.json top "$IODB" CABGA256 clk > pins.lpf; rm -f ports.json ) || { echo "$name FAIL: ports"; return; }
	SEEDN=1 SYN_CACHE="" timeout -k 5 900 bash "$ROOT/scripts/build.sh" "$D" "$B" > "$C/build.log" 2>&1 || { echo "$name FAIL: build (or 900 s, Yosys may have mapped a memory to flip-flops): $(tail -1 "$C/build.log")"; return; }
	if [ "$expect" != - ]; then
		res=$(python3 "$HERE/expect.py" "$B/syn0/design.json" "$expect") || { echo "$name FAIL: Yosys made something else: $res"; return; }
	fi
	local chk; chk=$(bash "$ROOT/scripts/check.sh" "$D" "$B/design.bit" "$C/chk" 2>&1 | tail -1)
	local line="$name: $chk"
	[ $PRUNE = 1 ] && rm -rf "$C/chk"
	if [ "$muts" = checkfails ]; then	# not modelled: the check must say so
		case "$chk" in "CHECK FAIL: "*"not modelled"*) ;; *) echo "$name FAIL: expected a loud failure, got: ${chk:-no output}"; return ;; esac
		muts=-
	elif [ "$muts" = checkdiffers ]; then	# no behaviour in the model: the comparison must fail
		case "$chk" in "CHECK FAIL: first difference"*) ;; *) echo "$name FAIL: expected a difference, got: ${chk:-no output}"; return ;; esac
		muts=-
	else
		case "$chk" in "CHECK PASS"*) ;; *) echo "$name FAIL: ${chk:-no output from check.sh}"; return ;; esac
	fi
	if [ $FORMAL = 1 ]; then
		local eq; eq=$(bash "$ROOT/scripts/formal_ecp5.sh" "$D" "$B" 2>&1 | tail -1)
		line="$line; $eq"
	fi
	if [ $MUT = 1 ] && [ "$muts" != - ]; then
		local tot=0 caught=0 surv=""
		IFS=',' read -ra MS <<< "$muts"
		for m in "${MS[@]}"; do
			mkdir -p "$C/m/$m"
			python3 "$ROOT/scripts/mutate_ecp5.py" "$B/design.config" "$C/m/$m/design.config" "$m" > "$C/m/$m/note" 2>&1 || { surv="$surv $m(no such cell here: $(tail -1 "$C/m/$m/note"))"; continue; }
			"$ECPPACK" "$C/m/$m/design.config" "$C/m/$m/design.bit" 2> "$C/m/$m/pack.log" || { surv="$surv $m(does not pack, rc $?: $(tail -1 "$C/m/$m/pack.log" | cut -c1-80))"; continue; }
			tot=$((tot + 1))
			local r; r=$(bash "$ROOT/scripts/check.sh" "$D" "$C/m/$m/design.bit" "$C/m/$m/chk" 2>&1 | tail -1)
			case "$r" in "CHECK PASS"*) surv="$surv $m(check passes)" ;; *) caught=$((caught + 1)) ;; esac
			if [ $FORMAL = 1 ]; then
				read -r vi entry _ s _ < "$B/best.txt"
				r=$(bash "$ROOT/scripts/equiv_ecp5.sh" "$D" "$(cat "$B/$vi/synth.txt")" "$B/formal/s$s.json" "$C/m/$m/design.bit" "$C/m/$m/eq" 2>&1 | tail -1)
				case "$r" in "EQUIV PASS"*) surv="$surv $m(formal passes)" ;; esac
			fi
			[ $PRUNE = 1 ] && rm -rf "$C/m/$m"
		done
		line="$line; planted $caught/$tot caught by check${surv:+; survivors:$surv}"
	fi
	echo "$line"
	[ $PRUNE = 1 ] && rm -rf "$C"
}
export -f one
export W HERE ROOT IODB MUT FORMAL ECPPACK PRUNE
n=0
while read -r name src macros expect muts; do
	case "$name" in ""|\#*) continue ;; esac
	[[ "$name" =~ $RE ]] || continue
	one "$name" "$src" "$macros" "$expect" "$muts" &
	n=$((n + 1))
	if [ $((n % JOBS)) = 0 ]; then wait; fi
done < "$HERE/cases.txt"
wait

#!/usr/bin/env bash
# test_cli.sh <work dir>   every failure path of bin/fpgaflow, each made to happen: the exit status and the words the user sees. iCE40HX1K, one seed: seconds per
# build. A programmer stand-in on PATH shows that `program` never runs anything. Prints one line per test and a last line; exit status 1 on any failure.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; S="$ROOT/tests/smoke"; F=(python3 "$ROOT/bin/fpgaflow")
W="$(realpath -m "${1:?work dir}")"; rm -rf "$W"; mkdir -p "$W"; cd "$W"
fails=0; n=0
# t <name> <exit status> <text in the output> <command ...>
t() {
	local name=$1 want=$2 text=$3; shift 3
	n=$((n + 1))
	local o r; o=$("$@" 2>&1); r=$?
	if [ "$r" != "$want" ]; then echo "FAIL $name: exit status $r, expected $want: $(echo "$o" | tail -2 | cut -c1-200)"; fails=$((fails + 1))
	elif ! grep -q -E -- "$text" <<< "$o"; then echo "FAIL $name: no \"$text\" in: $(echo "$o" | tail -3 | cut -c1-200)"; fails=$((fails + 1))
	else echo "ok   $name: $r"; fi
}
B=(--device iCE40HX1K --package tq144 --seeds 1 --no-formal)
P="$S/pins_ice40.pcf"; V="$S/counter.v"

# refused before anything runs
t "no such device" 2 "unknown device" "${F[@]}" build "$V" "$P" --device nosuch
t "blocked device" 2 "is blocked" "${F[@]}" build "$V" "$P" --device LCMXO256 -o blocked
[ -e blocked ] && { echo "FAIL blocked device: wrote a build directory"; fails=$((fails + 1)); }
t "no device" 2 "--device is required" "${F[@]}" build "$V" "$P"
t "no package" 2 "needs --package" "${F[@]}" build "$V" "$P" --device iCE40HX1K -o a0
t "wrong package" 2 "has no package" "${F[@]}" build "$V" "$P" --device iCE40HX1K --package sg48 -o a0
t "no pin file" 2 "no pin file" "${F[@]}" build "$V" --device iCE40HX1K --package tq144 -o a0
t "no source" 2 "no Verilog" "${F[@]}" build "$P" --device iCE40HX1K --package tq144 -o a0
t "missing source" 2 "no such source" "${F[@]}" build nosuch.v "$P" "${B[@]}" -o a0
t "SystemVerilog supported" 3 "check: PASS" bash -c "cp '$V' x.sv; ${F[*]@Q} build x.sv '$P' --device iCE40HX1K --package tq144 --seeds 1 --no-formal -o a_sv"
t "--effort fast preset" 3 "check: PASS" "${F[@]}" build "$V" "$P" --device iCE40HX1K --package tq144 --effort fast --no-formal -o a_eff
t "doctor subcommand" 0 "fpgaflow doctor:" "${F[@]}" doctor
t "space in a file name" 2 "spaces" bash -c "cp '$V' 'a b.v'; ${F[*]@Q} build 'a b.v' '$P' --device iCE40HX1K --package tq144 -o a0"
t "not a known file type" 2 "not a Verilog" bash -c "cp '$V' x.txt; ${F[*]@Q} build x.txt --device iCE40HX1K --package tq144 -o a0"
echo 'module bad (input a; output b); endmodule' > syntax.v
t "Verilog syntax error" 2 "does not read" "${F[@]}" build syntax.v "$P" "${B[@]}" -o a1
t "tool missing" 2 "tools for iCE40 not found" env NEXTPNR=/nonexistent/nextpnr "${F[@]}" build "$V" "$P" "${B[@]}" -o a1
t "tool missing, nexus" 2 "tools for CrossLink-NX not found" env NEXTPNR_NEXUS=/nonexistent/x "${F[@]}" build "$V" "$S/pins_lifcl.pdc" --device LIFCL-40 --package CABGA400 -o a1

# constraints, with a build's checks in front of them
sed 's/set_io q\[0\] 2/set_io q[0] 999/' "$P" > badpin.pcf
t "pin not in the package" 2 "not a pin of package" "${F[@]}" build "$V" badpin.pcf "${B[@]}" -o a2
echo 'set_io nosuchport 3' | cat "$P" - > badport.pcf
t "port not in the design" 2 "not in the design" "${F[@]}" build "$V" badport.pcf "${B[@]}" -o a2
grep -v 'q\[3\]' "$P" > missing.pcf
t "a port without a pin" 2 "have no pin: q\[3\]" "${F[@]}" build "$V" missing.pcf "${B[@]}" -o a2
echo 'set_ioo clk 21' > typo.pcf
t "typo in a constraint" 2 "unknown PCF command" "${F[@]}" build "$V" typo.pcf "${B[@]}" -o a2
echo 'create_clock -period 40 [get_ports nosuchclk]' > badclk.sdc
t "SDC clock on no port" 2 "clock port nosuchclk is not in the design" "${F[@]}" build "$V" "$P" badclk.sdc "${B[@]}" -o a2
t "--auto-pins on iCE40" 3 "WARNING: --auto-pins" "${F[@]}" build "$V" --auto-pins --device iCE40HX1K --package tq144 --seeds 1 --no-check -o a2_auto
t "--allow-unconstrained accepts missing pin" 3 "bitstream:" "${F[@]}" build "$V" missing.pcf --allow-unconstrained --device iCE40HX1K --package tq144 --seeds 1 --no-check -o a2_unc
printf 'set_false_path -from [get_ports rst]\ncreate_clock -period 40 [get_ports clk]\n' > drop.sdc
t "strict: a statement that cannot apply" 2 "strict-constraints" "${F[@]}" build "$V" "$P" drop.sdc "${B[@]}" --strict-constraints -o a2
t "constraints alone, errors" 2 "errors" "${F[@]}" constraints badpin.pcf typo.pcf --device iCE40HX1K --package tq144
t "constraints alone, strict" 1 "1 statements not applied" "${F[@]}" constraints "$P" drop.sdc --device iCE40HX1K --package tq144 --strict
t "constraints to LPF, reports what has no form" 0 'LOCATE COMP "q\[0\]" SITE "2"' "${F[@]}" constraints "$P" --to lpf
t "LPF to iCE40: IO_TYPE reported" 0 "IO_TYPE=LVCMOS33 has no PCF form" "${F[@]}" constraints "$S/pins_ecp5.lpf" --to pcf

# translation: the same pins and clock in another format must give the same bitstream, bit for bit
"${F[@]}" constraints "$P" --to lpf -o same.lpf > /dev/null
"${F[@]}" constraints "$P" --to pdc -o same.pdc > /dev/null
"${F[@]}" build "$V" "$P" --device iCE40HX1K --package tq144 --seeds 1 --no-check -o t0 > /dev/null
for x in lpf pdc; do
	"${F[@]}" build "$V" same.$x --device iCE40HX1K --package tq144 --seeds 1 --no-check -o t$x > /dev/null
	n=$((n + 1))
	if cmp -s t0/design.bin t$x/design.bin; then echo "ok   a $x file gives the PCF's bitstream"; else echo "FAIL a $x file gives another bitstream than the PCF"; fails=$((fails + 1)); fi
done
grep -v set_frequency "$P" > nofreq2.pcf; cat > clk.sdc <<'EOF'
create_clock -period 40 [get_ports clk]
EOF
"${F[@]}" build "$V" nofreq2.pcf clk.sdc --device iCE40HX1K --package tq144 --seeds 1 --no-check -o tsdc > /dev/null
n=$((n + 1))
if cmp -s t0/design.bin tsdc/design.bin; then echo "ok   PCF pins + SDC clock give the same bitstream"; else echo "FAIL PCF pins + SDC clock give another bitstream"; fails=$((fails + 1)); fi

# the build fails
python3 - > toobig.v <<'PY'
print("module toobig (input clk, input d, output q); reg [999:0] s; always @(posedge clk) s <= {s[998:0], d} ^ {s[0], s[999:1]}; assign q = s[999]; endmodule")
PY
awk 'BEGIN {split("clk d q", n)} NR <= 3 {print "set_io", n[NR], $3}' "$ROOT/designs/acc2_lp384/pins.pcf" > toobig.pcf
t "does not fit the device" 4 "BUILD FAILED" "${F[@]}" build toobig.v toobig.pcf --device iCE40LP384 --package cm49 --seeds 1 -o a3

# a good build, not fully checked: it says so, and the exit status says so
t "--no-check" 3 "NOT CHECKED" "${F[@]}" build "$V" "$P" --device iCE40HX1K --package tq144 --seeds 1 --no-check -o b1
t "--no-formal" 3 "NOT PROVEN" "${F[@]}" build "$V" "$P" "${B[@]}" -o b2
t "dropped statements are said again" 3 "1 statements were not applied" "${F[@]}" build "$V" "$P" drop.sdc "${B[@]}" -o b3
t "a clock net not in the netlist" 3 "clock net nosuchnet is not in the netlist" bash -c "printf 'set_frequency nosuchnet 25\n' | cat '$P' - > net.pcf; ${F[*]@Q} build '$V' net.pcf --device iCE40HX1K --package tq144 --seeds 1 --no-formal -o b4"
t "report of a build that was not checked" 3 "NOT CHECKED" "${F[@]}" report b1
t "timing missed" 1 "TARGET MISSED" "${F[@]}" build "$V" "$P" "${B[@]}" --freq 2000 -o b5
t "no clock target: no verdict" 3 "no clock frequency was given" bash -c "grep -v set_frequency '$P' > nofreq.pcf; ${F[*]@Q} build '$V' nofreq.pcf --device iCE40HX1K --package tq144 --seeds 1 --no-formal -o b6"
sed 's/\bclk\b/foo/g' "$V" > noclk.v; sed 's/set_io clk/set_io foo/; /set_frequency/d' "$P" > noclk.pcf
t "no clock port" 3 "no clock port is named" "${F[@]}" build noclk.v noclk.pcf "${B[@]}" -o b7
t "a clock of fractional MHz" 3 "target clk 48.5 MHz: met" "${F[@]}" build "$V" "$P" "${B[@]}" --freq 48.5 -o b9
t "--clock names no port" 2 "not a port" "${F[@]}" build "$V" "$P" "${B[@]}" --clock nosuch -o b8

# subcommands on nothing
mkdir empty
t "check: not a design" 2 "neither a design" "${F[@]}" check empty
"${F[@]}" new d1 "$V" "$P" --device iCE40HX1K --package tq144 > /dev/null 2>&1
t "new: already there" 2 "already has" "${F[@]}" new d1 "$V" "$P" --device iCE40HX1K --package tq144
t "new: blocked device" 2 "is blocked" "${F[@]}" new d2 "$V" "$P" --device LCMXO256
t "check before a build" 3 "NOT CHECKED: no bitstream" "${F[@]}" check d1
t "formal before a build" 3 "NOT PROVEN: no build" "${F[@]}" formal d1
t "timing before a build" 3 "NOT RUN" "${F[@]}" timing d1
t "report before a build" 3 "no record" "${F[@]}" report d1
t "program before a build" 2 "build first" "${F[@]}" program d1

# build from a design directory made by new, then break things
t "build of a new design directory" 0 "check and formal check passed" "${F[@]}" build d1 --seeds 1
t "check, passes" 0 "check: PASS" "${F[@]}" check d1
t "formal, passes" 0 "formal: PASS" "${F[@]}" formal d1
t "report, passes" 0 "check and formal check passed" "${F[@]}" report d1
cp d1/build/design.asc good.asc
python3 "$ROOT/scripts/mutate.py" good.asc planted.asc d1/build/check/gate/gate.v > /dev/null
t "check of a planted file" 1 "check: FAIL" "${F[@]}" check d1 --bitstream planted.asc
cp planted.asc d1/build/design.asc
t "formal of a planted build" 1 "formal: FAIL" "${F[@]}" formal d1
cp good.asc d1/build/design.asc
t "formal again, restored" 0 "formal: PASS" "${F[@]}" formal d1
printf '#!/bin/sh\necho "EQUIV FAIL: x.py: ValueError: planted crash"\n' > crash.sh
t "a formal check that crashes: neither a pass nor a failure of the bitstream" 3 "itself crashed" env EQUIV_SH="$W/crash.sh" "${F[@]}" formal d1
t "a check that dies gives no verdict: not a pass" 3 "no verdict" env ICEBOX_VLOG=/bin/false "${F[@]}" check d1
t "a check that hangs: not a pass" 3 "timed out" env FPGAFLOW_CHECK_TIMEOUT=0.01 "${F[@]}" check d1
t "a formal check that hangs: not a pass" 3 "timed out" env FPGAFLOW_FORMAL_TIMEOUT=0.01 "${F[@]}" formal d1
"${F[@]}" check d1 > /dev/null; "${F[@]}" formal d1 > /dev/null
printf '\n' >> d1/build/design.bin
t "bitstream changed after its checks" 3 "CHANGED since the build" "${F[@]}" report d1
"${F[@]}" build d1 --seeds 1 > /dev/null

# a family with no check: the table is what decides, and a false table is caught
if [ ! -e "$ROOT/scripts/formal_machxo.sh" ]; then
	awk -F'\t' 'BEGIN {OFS = "\t"} $2 == "LCMXO2-1200" {$14 = "yes"} {print}' "$ROOT/lib/devices.tsv" > lying.tsv
	"${F[@]}" new d3 "$V" "$S/pins_xo2.lpf" --device LCMXO2-1200HC --package TQFP144 > /dev/null 2>&1
	t "the table claims a formal check that is not there" 3 "NOT PROVEN: the table says" env FPGAFLOW_TABLE="$W/lying.tsv" "${F[@]}" formal d3
fi

# sim
cat > tb_ok.v <<'EOF'
module tb; reg clk = 0, rst = 1, en = 1; wire [7:0] q; wire tick;
	counter dut (.clk(clk), .rst(rst), .en(en), .q(q), .tick(tick));
	always #5 clk = ~clk;
	initial begin #100 rst = 0; #1000 if (q === 8'bx) $display("FAIL q is x"); else $display("q=%h", q); $finish; end
endmodule
EOF
sed 's/if (q === 8.bx) \$display("FAIL q is x"); else \$display("q=%h", q);/$display("FAIL on purpose");/' tb_ok.v > tb_fail.v
sed 's/\$finish;//' tb_ok.v > tb_hang.v
echo 'module tb; syntax error here' > tb_bad.v
t "sim RTL with a testbench" 0 "sim rtl: finished" "${F[@]}" sim d1 --tb tb_ok.v
t "sim both" 0 "sim post: finished" "${F[@]}" sim d1 --tb tb_ok.v --both
t "sim, the testbench reports a failure" 1 "FAIL on purpose" "${F[@]}" sim d1 --tb tb_fail.v
t "sim post, the testbench reports a failure" 1 "FAIL on purpose" "${F[@]}" sim d1 --tb tb_fail.v --post
t "sim, no finish" 1 "no .finish within" "${F[@]}" sim d1 --tb tb_hang.v --timeout 3
t "sim, the testbench does not compile" 1 "does not compile" "${F[@]}" sim d1 --tb tb_bad.v
t "sim, no such testbench" 2 "no testbench" "${F[@]}" sim d1 --tb nosuch.v
t "sim, generated stimulus says what it is" 0 "only shows that the design simulates" "${F[@]}" sim d1

# program: prints, never runs. Stand-ins on PATH would leave a mark
mkdir -p fake; for p in iceprog ecpprog openFPGALoader ecpdap; do printf '#!/bin/sh\ntouch "%s/RAN_%s"\n' "$W" "$p" > fake/$p; chmod +x fake/$p; done
t "program prints the command" 0 "iceprog -S .*design.bin" env PATH="$W/fake:$PATH" "${F[@]}" program d1
t "program says it did not run it" 0 "NOT run" env PATH="$W/fake:$PATH" "${F[@]}" program d1
t "program flash, all installed tools of the family" 0 "openFPGALoader -b <your board> -f" env PATH="$W/fake:$PATH" "${F[@]}" program d1 --flash
t "program with a tool that does not fit" 3 "does not fit" env PATH="$W/fake:$PATH" "${F[@]}" program d1 --tool ecpdap
t "program warns: bitstream not checked" 3 "has not passed check and formal" env PATH="$W/fake:$PATH" "${F[@]}" program b1
t "program a file with no record" 3 "no record of a check" env PATH="$W/fake:$PATH" "${F[@]}" program good.asc --device iCE40HX1K
t "program: no programmer installed" 3 "No programmer for .* is installed" env PATH=/usr/bin:/bin "$(command -v python3)" "$ROOT/bin/fpgaflow" program d1
t "program: blocked device" 2 "is blocked" "${F[@]}" program good.asc --device LCMXO256
cp d1/build/design.bin good.bin; printf '
' >> d1/build/design.bin
t "program: bitstream changed after its checks" 3 "CHANGED since the build" env PATH="$W/fake:$PATH" "${F[@]}" program d1
cp good.bin d1/build/design.bin
if ls "$W"/RAN_* > /dev/null 2>&1; then echo "FAIL program RAN a programmer: $(ls "$W"/RAN_*)"; fails=$((fails + 1)); else echo "ok   no programmer stand-in was started"; fi
if grep -n -E 'subprocess[^#]*(iceprog|ecpprog|openFPGALoader|ecpdap)' "$ROOT/bin/fpgaflow"; then echo "FAIL the source starts a programmer"; fails=$((fails + 1)); fi

if [ $fails = 0 ]; then echo "cli: $n paths as expected"; exit 0; fi
echo "cli: $fails of $n failed"; exit 1

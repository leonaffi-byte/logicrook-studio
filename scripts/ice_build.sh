#!/usr/bin/env bash
# ice_build.sh <design dir>   iCEcube2 2020.12 reference build (Git Bash, valid iCEcube2 licence), steps as the GUI:
# Synplify -> edifparser -> placer -> packer -> router -> netlister -> timer -> bitmap.
# Without pins.pcf the pins are left to iCEcube2 and its choice is written to pins.pcf (used by both flows after).
# Output in <design dir>/ice/: bitmap.bin, times.txt (seconds per step), build_log.txt
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/scripts/env.sh"
D="$(cd "$1" && pwd)"; read_design_cfg "$D" TOP CLK FREQ SRCS; export ICE_MAX_GB
ICE="C:/lscc/iCEcube2.2020.12"; OPT="$ICE/sbt_backend/bin/win32/opt"; ICEW='C:\lscc\iCEcube2.2020.12'
DEVDIR="$ICEW\sbt_backend\devices"; DEV="$DEVDIR\\$ICE_DEV"; LIB="$DEVDIR\\$ICE_LIB"
TRANSLATOR="$ICEW\sbt_backend\bin\sdc_translator.tcl"
export SBT_DIR="$ICE/sbt_backend" TCL_LIBRARY="$ICE/sbt_backend/bin/win32/lib/tcl8.4" \
	LD_LIBRARY_PATH="$ICE/sbt_backend/lib/win32/opt" SYNPLIFY_PATH="$ICE/synpbase" \
	LM_LICENSE_FILE="${ICE_LICENSE_FILE:?set ICE_LICENSE_FILE to the iCEcube2 licence file}"
B="$D/ice"; rm -rf "$B"; mkdir -p "$B"; cd "$B"
for f in $SRCS; do cp "$D/$f" .; done; cp "$ROOT"/lib/fw/fw_init*.vh .	# firmware of the CPU benchmarks
P="$(cygpath -m "$B")"; SBT="$P/impl/sbt"; NETLIST="$SBT/netlist/oadb-$TOP"; OUT="$SBT/outputs"
mkdir -p impl/sbt/{constraint,netlist,Temp,outputs/{placer,packer,router,netlister,simulation_netlist,timer,bitmap}}
echo "create_clock -period $(awk -v f=$FREQ 'BEGIN{printf "%.3f", 1000/f}') -name {$CLK} [get_ports {$CLK}]" > impl/sbt/constraint/clk.sdc
if [ -f "$D/pins.pcf" ]; then sed 's/$/ -io_std SB_LVCMOS -pullup no/' "$D/pins.pcf" > impl/sbt/constraint/pins.pcf; else : > impl/sbt/constraint/pins.pcf; fi
{ for f in $SRCS; do case "$f" in *[][{}]*) echo "$f: rename the file, Tcl cannot take [ ] { } in its name" >&2; exit 2 ;; esac; echo "add_file -verilog -lib work {$f}"; done
  # Synplify promotes too many nets to global buffers for some designs (iCEcube2 then fails in IO placement)
  [ -n "${ICE_MAX_GB:-}" ] && { echo "define_global_attribute syn_global_buffers $ICE_MAX_GB" > syn.fdc; echo 'add_file -fpga_constraint "syn.fdc"'; }
  cat <<P
impl -add impl -type fpga
set_option -vlog_std v2001
set_option -technology $ICE_TECH
set_option -part $ICE_PART
set_option -package $ICE_PKG
set_option -frequency $FREQ
set_option -write_verilog 1
set_option -write_vhdl 0
set_option -maxfan 10000
set_option -disable_io_insertion 0
set_option -pipe 1
set_option -retiming 0
set_option -fixgatedclocks 2
set_option -fixgeneratedclocks 0
set_option -symbolic_fsm_compiler 1
set_option -resource_sharing 1
set_option -write_apr_constraint 1
set_option -top_module $TOP
project -result_format "edif"
project -result_file ./impl/$TOP.edf
project -log_file "./impl/$TOP.srr"
impl -active impl
P
} > syn.prj
T0=$(date +%s.%N); : > times.txt
t() { echo "$1 $(awk -v a=$(date +%s.%N) -v b=$T0 'BEGIN{printf "%.1f", a-b}')" >> times.txt; T0=$(date +%s.%N); }
exec > build_log.txt 2>&1
"$OPT/synpwrap/synpwrap.exe" -prj syn.prj -log impl/$TOP.srr; t synthesis
grep -E "^@E:" impl/$TOP.srr && exit 1 || true
"$OPT/edifparser.exe" "$DEV" "$P/impl/$TOP.edf" "$SBT/netlist" "-p$ICE_PKG" "-y$SBT/constraint/pins.pcf" "-s$SBT/constraint/clk.sdc" -c --devicename $ICE_PART
[ -s impl/sbt/Temp/sbt_temp.sdc ] || cp impl/sbt/constraint/clk.sdc impl/sbt/Temp/sbt_temp.sdc; t edifparser
"$OPT/sbtplacer.exe" --des-lib "$NETLIST" --outdir "$OUT/placer" --device-file "$DEV" --package $ICE_PKG --deviceMarketName $ICE_PART \
	--sdc-file "$SBT/Temp/sbt_temp.sdc" --lib-file "$LIB" --effort_level std --out-sdc-file "$OUT/placer/${TOP}_pl.sdc"; t placer
"$OPT/packer.exe" "$DEV" "$NETLIST" --package $ICE_PKG --outdir "$OUT/packer" --DRC_only --translator "$TRANSLATOR" \
	--src_sdc_file "$OUT/placer/${TOP}_pl.sdc" --dst_sdc_file "$OUT/packer/${TOP}_pk.sdc" --devicename $ICE_PART
"$OPT/packer.exe" "$DEV" "$NETLIST" --package $ICE_PKG --outdir "$OUT/packer" --translator "$TRANSLATOR" \
	--src_sdc_file "$OUT/placer/${TOP}_pl.sdc" --dst_sdc_file "$OUT/packer/${TOP}_pk.sdc" --devicename $ICE_PART; t packer
"$OPT/sbrouter.exe" "$DEV" "$NETLIST" "$LIB" "$OUT/packer/${TOP}_pk.sdc" --outdir "$OUT/router" \
	--sdf_file "$OUT/simulation_netlist/${TOP}_sbt.sdf" --pin_permutation; t router
"$OPT/netlister.exe" --verilog "$OUT/simulation_netlist/${TOP}_sbt.v" --vhdl "$OUT/simulation_netlist/${TOP}_sbt.vhd" --lib "$NETLIST" \
	--view rt --device "$DEV" --splitio --in-sdc-file "$OUT/packer/${TOP}_pk.sdc" --out-sdc-file "$OUT/netlister/${TOP}_sbt.sdc"; t netlister
"$OPT/sbtimer.exe" --des-lib "$NETLIST" --lib-file "$LIB" --sdc-file "$OUT/netlister/${TOP}_sbt.sdc" \
	--sdf-file "$OUT/simulation_netlist/${TOP}_sbt.sdf" --report-file "$OUT/timer/${TOP}_timing.rpt" --device-file "$DEV" --timing-summary; t timer
"$OPT/bitmap.exe" "$DEV" --design "$NETLIST" --device_name $ICE_PART --package $ICE_PKG --outdir "$OUT/bitmap" \
	--low_power on --init_ram on --init_ram_bank 1111 --frequency low --warm_boot on; t bitmap
cp "$OUT/bitmap/${TOP}_bitmap.bin" bitmap.bin; cp impl/$TOP.vm "$D/synplify.vm"
if [ ! -f "$D/pins.pcf" ]; then
	grep -v '^\*' "$OUT/packer/${TOP}_pin_table.CSV" | awk -F', *' '$3!="not used" && $3!="" && $1 ~ /^[A-Z]*[0-9]+$/ {print "set_io " $3 " " $1}' > "$D/pins.pcf"
fi
grep -E "LogicCells|BRAMs" build_log.txt | tail -2 >> times.txt

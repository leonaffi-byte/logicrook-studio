# Optional reference run using a separately installed Vivado. Start from
# a fresh folder containing <top>.v and the benchmark pins.xdc.
# vivado -mode batch -source benchmark_artix7_vivado.tcl -tclargs counter
set top [lindex $argv 0]
if {$top ni {counter crc8 acc8 fir}} {error "Unknown benchmark top"}
set part xc7a35tcpg236-1
read_verilog $top.v
read_xdc pins.xdc
synth_design -top $top -part $part
opt_design
place_design
route_design
report_utilization -file utilization.rpt
report_timing_summary -file timing.rpt
report_route_status -file routing.rpt
set clocks [get_clocks]
if {[llength $clocks] != 1} { error "Expected a single primary clock" }
set period [get_property PERIOD $clocks]
set worst [get_timing_paths -setup -from [all_registers] -to [all_registers] -max_paths 1]
if {[llength $worst] != 1} { error "Missing register-to-register path" }
set slack [get_property SLACK $worst]
set estimate [expr {1000.0 / ($period - $slack)}]
write_bitstream design.bit
set out [open result.csv w]
puts $out "design,period_ns,setup_slack_ns,estimated_mhz"
puts $out "$top,$period,$slack,$estimate"
close $out

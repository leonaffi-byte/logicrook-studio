# Optional independent check of the packages absent from OpenXC7.
# Use Vivado batch mode in a scratch folder and pass a new output directory.
# Export the GPIO map, fabric inventory and per-frame CRC image. No board or programming.
if {$argc != 1} {error "Expected one output directory"}
set output [file normalize [lindex $argv 0]]
if {[file exists $output]} {error "Choose a new output directory"}
file mkdir $output
set source_file [file join $output top.v]
set fid [open $source_file w]
puts $fid {module top(input a, output b); assign b=~a; endmodule}
close $fid

set table [file join [file dirname [info script]] .. .. lib artix7.tsv]
set fid [open $table r]
set parts {}
while {[gets $fid line] >= 0} {
    if {[string index $line 0] eq "#"} {continue}
    set fields [split $line "\t"]
    if {[lindex $fields 1] ni {XC7A12T XC7A15T XC7A25T XC7A75T}} {continue}
    foreach pkg [split [lindex $fields 8] ,] {
        lappend parts [string tolower "[lindex $fields 1]$pkg-1"]
    }
}
close $fid

cd $output

set_param tcl.collectionResultDisplayLimit 0
set_param general.maxThreads 4
foreach p $parts {
    puts "Device $p"
    file mkdir $p
    create_project -in_memory -part $p
    read_verilog $source_file
    if {[catch {
        set full [expr {$p in {xc7a12tcpg238-1 xc7a15tcpg236-1 xc7a25tcpg238-1 xc7a75tfgg484-1}}]
        if {$full} {
            synth_design -top top -part $p
        } else {
            synth_design -rtl -top top -part $p
        }
        set pins [lsort [get_package_pins -filter {IS_GENERAL_PURPOSE == 1}]]
        set f [open $p/gpio.tsv w]
        foreach pin $pins {
            set site [get_sites -of_objects [get_package_pins $pin]]
            puts $f "$pin\t[get_property BANK [get_package_pins $pin]]\t$site\t[get_tiles -of_objects $site]\t[get_property PIN_FUNC [get_package_pins $pin]]"
        }
        close $f
        if {$full} {
            foreach n {0 1} port {a b} {
                set_property PACKAGE_PIN [lindex $pins $n] [get_ports $port]
                set_property IOSTANDARD LVCMOS33 [get_ports $port]
            }
            set_property CFGBVS VCCO [current_design]
            set_property CONFIG_VOLTAGE 3.3 [current_design]
            set f [open $p/sites.tsv w]
            set objs [get_sites]
            set available [list_property [lindex $objs 0]]
            puts $f "# $available"
            foreach site $objs kind [get_property SITE_TYPE $objs] prohibited [get_property -quiet PROHIBIT $objs] {
                puts $f "$site\t$kind\t$prohibited"
            }
            close $f
            set f [open $p/tiles.tsv w]
            set objs [get_tiles]
            foreach tile $objs kind [get_property TYPE $objs] {
                puts $f "$tile\t$kind"
            }
            close $f
            report_property -file $p/info.txt [get_parts $p]
            opt_design
            place_design
            route_design
            report_utilization -file $p/usage.txt
            write_bitstream -force $p/normal.bit
            set_property BITSTREAM.GENERAL.PERFRAMECRC YES [current_design]
            write_bitstream -force $p/perframe.bit
        }
        puts "Verified $p"
    } err]} {
        error "INVENTORY FAILED $p $err"
    }
    close_project
}
exit

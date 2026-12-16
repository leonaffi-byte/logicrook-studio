# Optional independent check of the packages absent from OpenXC7.
# Use Vivado batch mode in a scratch folder and pass a new output directory.
# Only package I/O names and bank numbers are read. No board or programming.
if {$argc != 1} {error "Expected one output directory"}
set output [file normalize [lindex $argv 0]]
if {[file exists $output]} {error "Choose a new output directory"}
file mkdir $output
set source_file [file join $output top.v]
set fid [open $source_file w]
puts $fid {module top(input a, output b); assign b=a; endmodule}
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
foreach part $parts {
    create_project -in_memory -part $part
    read_verilog $source_file
    synth_design -rtl -top top -part $part
    set pins [get_package_pins -filter {IS_GENERAL_PURPOSE == 1}]
    set fid [open [file join $output "$part.tsv"] w]
    foreach pin $pins {
        puts $fid "[get_property NAME $pin]\t[get_property BANK $pin]"
    }
    close $fid
    close_project
}

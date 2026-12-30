# Digilent Basys 3 (XC7A35T CPG236), 100 MHz
# Bank 34: clk (W5); Bank 14: led[0..7] (all LVCMOS33, DRIVE 4 mA, SLEW SLOW)
create_clock -period 10 [get_ports clk]
set_property -dict {PACKAGE_PIN W5 IOSTANDARD LVCMOS33} [get_ports {clk}]
set_property -dict {PACKAGE_PIN U16 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[0]}]
set_property -dict {PACKAGE_PIN E19 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[1]}]
set_property -dict {PACKAGE_PIN U19 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[2]}]
set_property -dict {PACKAGE_PIN V19 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[3]}]
set_property -dict {PACKAGE_PIN W18 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[4]}]
set_property -dict {PACKAGE_PIN U15 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[5]}]
set_property -dict {PACKAGE_PIN U14 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[6]}]
set_property -dict {PACKAGE_PIN V14 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports {led[7]}]

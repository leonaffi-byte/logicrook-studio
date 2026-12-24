# RF1761 example for software verification only.
set_property -dict { PACKAGE_PIN AJ32 IOSTANDARD LVCMOS18 } [get_ports {en}]
set_property -dict { PACKAGE_PIN J25 IOSTANDARD LVDS } [get_ports {clk_p}]
set_property -dict { PACKAGE_PIN J26 IOSTANDARD LVDS } [get_ports {clk_n}]
set_property -dict { PACKAGE_PIN AJ33 IOSTANDARD LVCMOS18 } [get_ports {led}]
create_clock -name external -period 10.000 [get_ports {clk_p}]

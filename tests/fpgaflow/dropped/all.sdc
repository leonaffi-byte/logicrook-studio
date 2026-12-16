create_clock -name a -period 10 -waveform {0 3} [get_ports clk]
create_clock -name v -period 5
create_generated_clock -name g -divide_by 2 -source [get_ports clk] [get_nets d]
set_false_path -from [get_ports rst]
set_input_delay -clock a 2 [get_ports en]
set_multicycle_path 2 -to [get_ports q[0]]

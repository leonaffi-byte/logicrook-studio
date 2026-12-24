module top(input clk, input en, input rst, output led);assign led=en ? clk^rst : 1'bz;endmodule

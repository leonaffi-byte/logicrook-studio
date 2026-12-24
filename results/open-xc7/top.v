module top(input clk, input en, output led); assign led=clk ^ en; endmodule

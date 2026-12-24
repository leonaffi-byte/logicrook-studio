// 8-bit counter with asynchronous reset, enable, direction and a tri-state bus.
module counter(input clk, rst_n, en, down, oe, input [3:0] a,
               output [7:0] count, output match, inout [3:0] bus);
  reg [7:0] value;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) value <= 8'h00;
    else if (en) value <= down ? value - 1'b1 : value + 1'b1;
  assign count = value;
  assign match = value[3:0] == (a ^ bus);
  assign bus = oe ? value[7:4] : 4'bz;
endmodule

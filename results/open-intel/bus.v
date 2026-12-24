// MAX 7000E example. Read the pads even when the logic drives them.
module bus(input clk, input oe_n, input dir, input [1:0] d,
           inout [1:0] io, output t, output reg [1:0] seen);
  reg on = 0;
  always @(posedge clk) begin
    on <= dir ^ d[0];
    seen <= io;
  end
  assign io = (on & ~d[1]) ? {d[0], seen[0]} : 2'bzz;
  assign t = oe_n ? 1'bz : ^d;
endmodule

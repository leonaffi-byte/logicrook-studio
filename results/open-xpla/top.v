// Counter with load, a gated bidirectional pad, a transparent latch and a falling-edge register.
module top(input clk, rst, en, load, gate, input [3:0] d, output reg [3:0] q, output reg [3:0] held,
           output co, inout io);
  initial q = 9;
  reg s = 0;
  always @(posedge clk or posedge rst)
    if (rst) q <= 9; else if (load) q <= d; else if (en) q <= q + 1;
  always @(negedge clk) s <= io;
  always @* if (gate) held = d;
  assign co = &q ^ s;
  assign io = en & ~load ? q[3] : 1'bz;
endmodule

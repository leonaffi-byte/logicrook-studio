// SPDX-License-Identifier: MPL-2.0
// Counter with enable, adder, comparison, parity and a tri-state pin.
module top(input clk, input rst, input en, input [3:0] a, input [3:0] b,
           output reg [7:0] q, output [4:0] s, output lt, output x, inout io);
  always @(posedge clk)
    if (rst) q <= 0;
    else if (en) q <= q + a + io;
  assign s = a + b;
  assign lt = a < b;
  assign x = ^{a, b, q[7]};
  assign io = en ? 1'bz : q[3];
endmodule

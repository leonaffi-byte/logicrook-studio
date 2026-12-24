// SPDX-License-Identifier: MPL-2.0
// An up counter with a global clock and reset, a tri-state bus and one bidirectional pin.
module top(input clk, rst_n, en, oe, input [3:0] d, output reg [7:0] q, output [3:0] y, inout io, output seen);
  initial q = 0;
  always @(posedge clk or negedge rst_n) if (!rst_n) q <= 0; else if (en) q <= q + 1;
  assign y = oe ? d ^ q[3:0] : 4'bz;
  assign io = en ? q[7] : 1'bz;
  assign seen = io;
endmodule

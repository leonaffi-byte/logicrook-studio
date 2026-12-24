// SPDX-License-Identifier: MPL-2.0
module top(input clk, a, b, en, rst, output reg [3:0] q = 4'h3,
           inout bus, output z);
  always @(posedge clk or posedge rst)
    if (rst) q <= 0;
    else if (en) q <= q + 1'b1;
  assign bus = en ? a : 1'bz;
  assign z = bus ^ b;
endmodule

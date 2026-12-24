// SPDX-License-Identifier: MPL-2.0
module top(input [5:0] d, output [5:0] q, output reg z);
  assign q[0] = ~d[0];
  assign q[1] = ^d[1:0];
  assign q[2] = ^d[2:0];
  assign q[3] = ^d[3:0];
  assign q[4] = ^d[4:0];
  assign q[5] = ^d;
  always @* case (d[5:4])
    0: z = d[0];
    1: z = d[1];
    default: z = 1'bz;
  endcase
endmodule

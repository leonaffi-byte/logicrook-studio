// SPDX-License-Identifier: MPL-2.0
module top(input a, b, d, rst, en, output reg [3:0] q = 4'b1010, output reg r = 0);
  always @(negedge a or posedge rst)
    if (rst) q[0] <= 0; else if (en) q[0] <= d;
  always @(negedge a or posedge rst)
    if (rst) q[1] <= 1; else if (en) q[1] <= d;
  always @(negedge a)
    if (rst) q[2] <= 0; else if (en) q[2] <= d;
  always @(negedge a)
    if (rst) q[3] <= 1; else if (en) q[3] <= d;
  always @(posedge b) r <= d;
endmodule

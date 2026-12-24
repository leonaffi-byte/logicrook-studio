// SPDX-License-Identifier: MPL-2.0
// Every register type on both edges of two clocks, with set or reset values as initial values.
module regs(input c0, input c1, input ce, input sr, input [3:0] d, output reg [16:0] q);
  initial q = 17'b1_1010_1010_1010_1010;
  always @(posedge c0) if (sr) q[0] <= 0; else if (ce) q[0] <= d[0];
  always @(posedge c0) if (sr) q[1] <= 1; else if (ce) q[1] <= d[1];
  always @(negedge c0) if (sr) q[2] <= 0; else if (ce) q[2] <= d[2] ^ d[0];
  always @(negedge c0) if (sr) q[3] <= 1; else if (ce) q[3] <= d[3];
  always @(posedge c1 or posedge sr) if (sr) q[4] <= 0; else if (ce) q[4] <= d[0];
  always @(posedge c1 or posedge sr) if (sr) q[5] <= 1; else if (ce) q[5] <= d[1] & d[2];
  always @(negedge c1 or posedge sr) if (sr) q[6] <= 0; else q[6] <= d[2];
  always @(negedge c1 or posedge sr) if (sr) q[7] <= 1; else q[7] <= d[3];
  always @(posedge c0) q[9:8] <= {~q[8], d[0] ^ d[1]};
  always @(posedge c1) if (ce) q[11:10] <= q[10:9];
  // A start value that differs from the reset value needs a table before the register.
  always @(posedge c0) if (sr) q[16] <= 0; else q[16] <= d[2] | q[9];
  always @(posedge c0) q[15:12] <= q[15:12] + d;
endmodule

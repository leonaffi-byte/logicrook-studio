// SPDX-License-Identifier: MPL-2.0
module top(input [15:0] d, input [3:0] s, output q);
  assign q = d[s];
endmodule

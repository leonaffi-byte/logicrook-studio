// SPDX-License-Identifier: MPL-2.0
// Eight independent global clocks, each with its own counter.
module clocks(input [7:0] c, input rst, input en, output [7:0] y, output reg all);
  genvar i;
  generate for (i = 0; i < 8; i = i + 1) begin : g
    reg [3:0] n = 0;
    always @(posedge c[i]) if (rst) n <= 0; else if (en) n <= n + 1;
    assign y[i] = n[3] ^ n[i % 3];
  end endgenerate
  always @(negedge c[7] or posedge rst) if (rst) all <= 0; else all <= &y;
endmodule

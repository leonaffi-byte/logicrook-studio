// SPDX-License-Identifier: MPL-2.0
module top(input clk, output reg [3:0] y);
    always @(posedge clk)
        y <= y + 1'b1;
endmodule

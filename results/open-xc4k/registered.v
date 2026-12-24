// SPDX-License-Identifier: MPL-2.0
module top(input clk, a, b, en, rst, output reg q);
    always @(posedge clk or posedge rst) begin
        if (rst)
            q <= 1'b0;
        else if (en)
            q <= a ^ b;
    end
endmodule

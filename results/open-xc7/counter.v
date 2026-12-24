// Software test only. No board connections or timing have been verified.
module top(input wire clk_p, input wire clk_n, input wire en, output wire led);
    wire clk;
    IBUFDS #(
        .IOSTANDARD("LVDS"), .DIFF_TERM("FALSE"), .IBUF_LOW_PWR("FALSE")
    ) clk_pad (.I(clk_p), .IB(clk_n), .O(clk));
    reg [7:0] count = 0;
    always @(posedge clk)
        if (en) count <= count + 1'b1;
    assign led = count[7];
endmodule

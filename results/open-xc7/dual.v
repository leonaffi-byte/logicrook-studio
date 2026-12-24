// Software test only. The two counters have no data path between clock domains.
module top(input wire a_p, a_n, b_p, b_n, en_a, en_b, output wire led_a, led_b);
    wire clk_a, clk_b;
    IBUFDS #(.IOSTANDARD("LVDS"), .DIFF_TERM("FALSE"), .IBUF_LOW_PWR("FALSE"))
        pad_a (.I(a_p), .IB(a_n), .O(clk_a)),
        pad_b (.I(b_p), .IB(b_n), .O(clk_b));
    reg [7:0] a = 0, b = 0;
    always @(posedge clk_a) if (en_a) a <= a + 1'b1;
    always @(posedge clk_b) if (en_b) b <= b + 1'b1;
    assign led_a = a[7];
    assign led_b = b[7];
endmodule

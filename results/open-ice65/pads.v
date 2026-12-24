module top(input clk, input en, inout rst, output led);
    wire data, gclk;
    SB_GB gb(.USER_SIGNAL_TO_GLOBAL_BUFFER(clk), .GLOBAL_BUFFER_OUTPUT(gclk));
    SB_IO #(.PIN_TYPE(6'b101000)) io (
        .PACKAGE_PIN(rst), .D_OUT_0(en), .OUTPUT_ENABLE(en), .D_IN_0(data), .INPUT_CLK(gclk));
    SB_IO #(.PIN_TYPE(6'b010101)) outpad (
        .PACKAGE_PIN(led), .D_OUT_0(data), .OUTPUT_CLK(gclk));
endmodule

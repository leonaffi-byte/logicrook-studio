module pwm_top (
    input  wire       clk,
    input  wire       rst,
    input  wire [3:0] duty,
    output wire       led
);
    pwm_core u_pwm (
        .clk  (clk),
        .rst  (rst),
        .duty (duty),
        .out  (led)
    );
endmodule

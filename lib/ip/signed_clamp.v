// Clamp a signed sample between inclusive limits. Supply lower <= upper.
module signed_clamp(
    input wire signed [15:0] sample,
    input wire signed [15:0] lower,
    input wire signed [15:0] upper,
    output wire signed [15:0] y
);
    assign y = sample < lower ? lower : sample > upper ? upper : sample;
endmodule

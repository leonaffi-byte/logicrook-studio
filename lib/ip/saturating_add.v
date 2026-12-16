// Signed 16-bit sum clipped to the representable range.
module saturating_add(
    input wire signed [15:0] a,
    input wire signed [15:0] b,
    output wire signed [15:0] y,
    output wire clipped
);
    wire signed [16:0] sum = a + b;
    assign clipped = sum[16] ^ sum[15];
    assign y = clipped ? (sum[16] ? 16'h8000 : 16'h7fff) : sum[15:0];
endmodule

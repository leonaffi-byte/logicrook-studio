// Multiply signed Q1.15 values. Truncate low bits and saturate positive one.
module q15_multiplier(
    input wire signed [15:0] a,
    input wire signed [15:0] b,
    output wire signed [15:0] value
);
    wire signed [31:0] product = a * b;
    assign value = product == 32'h40000000 ? 16'h7fff : product[30:15];
endmodule

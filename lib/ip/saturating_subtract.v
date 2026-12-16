// Unsigned difference with underflow indication and a floor of zero.
module saturating_subtract(
    input wire [15:0] a,
    input wire [15:0] b,
    output wire [15:0] y,
    output wire underflow
);
    assign underflow = a < b;
    assign y = underflow ? 0 : a - b;
endmodule

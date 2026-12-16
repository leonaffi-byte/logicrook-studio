// Fletcher-16 byte update with two modulo-255 sums. Initialize both to zero.
module fletcher_sum(
    input wire [7:0] a,
    input wire [7:0] b,
    input wire [7:0] data_in,
    output wire [7:0] next_a,
    output wire [7:0] next_b
);
    wire [8:0] sum_a = a + data_in;
    wire [8:0] sum_b = b + next_a;
    assign next_a = sum_a >= 255 ? sum_a - 255 : sum_a;
    assign next_b = sum_b >= 255 ? sum_b - 255 : sum_b;
endmodule

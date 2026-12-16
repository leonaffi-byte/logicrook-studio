// Three registered stages, one signed product per cycle after filling.
// Decompose b as signed high byte times 256 plus unsigned low byte.
module signed_product(
    input wire clk,
    input wire signed [15:0] a, b,
    output reg signed [31:0] product
);
    reg signed [15:0] a_q, b_q;
    reg signed [23:0] upper, lower;
    always @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        upper <= a_q * $signed(b_q[15:8]);
        lower <= a_q * $signed({1'b0, b_q[7:0]});
        product <= $signed({upper, 8'b0}) + lower;
    end
endmodule

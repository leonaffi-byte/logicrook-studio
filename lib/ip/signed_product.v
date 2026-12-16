// Register two signed inputs and their full-width product. Check DSP mapping after routing.
module signed_product (
    input wire clk, input wire signed [15:0] a, b,
    output reg signed [31:0] product
);
    reg signed [15:0] a_q, b_q;
    always @(posedge clk) begin
        a_q <= a;
        b_q <= b;
        product <= a_q * b_q;
    end
endmodule

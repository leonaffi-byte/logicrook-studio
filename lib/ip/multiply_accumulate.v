// Accumulate signed products modulo 40 bits. Clear starts a fresh sum.
module multiply_accumulate(
    input wire clk,
    input wire rst,
    input wire signed [15:0] a,
    input wire signed [15:0] b,
    input wire enable,
    input wire clear,
    output reg signed [39:0] total
);
    always @(posedge clk) begin
        if (rst) begin
            total <= 0;
        end else begin
            if (clear) total <= 0;
            else if (enable) total <= total + a * b;
        end
    end
endmodule

// Registered full-precision product of two signed complex samples.
module complex_product(
    input wire clk,
    input wire rst,
    input wire signed [11:0] ar,
    input wire signed [11:0] ai,
    input wire signed [11:0] br,
    input wire signed [11:0] bi,
    output reg signed [24:0] real_out,
    output reg signed [24:0] imag_out
);
    always @(posedge clk) begin
        if (rst) begin
            real_out <= 0;
            imag_out <= 0;
        end else begin
            real_out <= ar * br - ai * bi;
            imag_out <= ar * bi + ai * br;
        end
    end
endmodule

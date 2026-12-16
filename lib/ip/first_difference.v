// First difference with an extra sign bit for transitions across zero.
module first_difference(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg signed [16:0] delta
);
    reg signed [15:0] last;
    always @(posedge clk) begin
        if (rst) begin
            last <= 0;
            delta <= 0;
        end else begin
            last <= sample;
            delta <= sample - last;
        end
    end
endmodule

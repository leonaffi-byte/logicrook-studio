// Three-tap [1,2,1] FIR. One new sample per cycle. Two registered stages.
// Keep the guard bits until the final arithmetic shift, including for -32768.
module fir_smoother(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg signed [15:0] filtered
);
    reg signed [15:0] previous, older;
    reg signed [16:0] outside_sum, middle;
    wire signed [17:0] total = outside_sum + middle;
    always @(posedge clk) begin
        if (rst) begin
            previous <= 0;
            older <= 0;
            outside_sum <= 0;
            middle <= 0;
            filtered <= 0;
        end else begin
            previous <= sample;
            older <= previous;
            outside_sum <= sample + older;
            middle <= {previous, 1'b0};
            filtered <= total >>> 2;
        end
    end
endmodule

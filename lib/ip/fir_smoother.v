// Signed three-tap low-pass FIR with weights 1, 2, 1 and gain normalization.
module fir_smoother(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg signed [15:0] filtered
);
    reg signed [15:0] previous, older;
    wire signed [17:0] total = sample + (previous <<< 1) + older;
    always @(posedge clk) begin
        if (rst) begin
            previous <= 0;
            older <= 0;
            filtered <= 0;
        end else begin
            previous <= sample;
            older <= previous;
            filtered <= total >>> 2;
        end
    end
endmodule

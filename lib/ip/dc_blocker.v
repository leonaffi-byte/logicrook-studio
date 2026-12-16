// Signed DC blocker. Subtract the previous input and feed back 255/256 of the last output.
module dc_blocker(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg signed [17:0] filtered
);
    reg signed [15:0] previous;
    always @(posedge clk) begin
        if (rst) begin
            previous <= 0;
            filtered <= 0;
        end else begin
            previous <= sample;
            filtered <= sample - previous + filtered - (filtered >>> 8);
        end
    end
endmodule

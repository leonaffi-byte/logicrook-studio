// Single-pole low-pass filter with coefficient 1/8. Signed arithmetic rounds down.
module leaky_integrator(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg signed [15:0] filtered
);
    wire signed [16:0] error = sample - filtered;
    always @(posedge clk) begin
        if (rst) begin
            filtered <= 0;
        end else begin
            filtered <= filtered + (error >>> 3);
        end
    end
endmodule

// Keep the largest unsigned sample since clear. Clear includes the current sample.
module peak_detector(
    input wire clk,
    input wire rst,
    input wire [15:0] sample,
    input wire clear,
    output reg [15:0] peak
);
    always @(posedge clk) begin
        if (rst) begin
            peak <= 0;
        end else begin
            if (clear || sample > peak) peak <= sample;
        end
    end
endmodule

// 24-bit direct digital synthesis phase accumulator with a wrap strobe.
module phase_accumulator(
    input wire clk,
    input wire rst,
    input wire [23:0] step,
    input wire enable,
    output reg [23:0] phase,
    output reg wrap
);
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            wrap <= 0;
        end else begin
            wrap <= 0;
            if (enable) {wrap,phase} <= {1'b0,phase} + step;
        end
    end
endmodule

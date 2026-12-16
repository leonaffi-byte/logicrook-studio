// Track a 16-bit input on enabled clocks, hold the previous value otherwise.
module sample_hold(
    input wire clk,
    input wire rst,
    input wire [15:0] sample,
    input wire enable,
    output reg [15:0] held
);
    always @(posedge clk) begin
        if (rst) begin
            held <= 0;
        end else begin
            if (enable) held <= sample;
        end
    end
endmodule

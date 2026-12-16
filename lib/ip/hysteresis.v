// Set at the high threshold and clear at the low threshold. Use lower < upper.
module hysteresis(
    input wire clk,
    input wire rst,
    input wire [11:0] sample,
    input wire [11:0] lower,
    input wire [11:0] upper,
    output reg state
);
    always @(posedge clk) begin
        if (rst) begin
            state <= 0;
        end else begin
            if (sample >= upper) state <= 1;
            else if (sample <= lower) state <= 0;
        end
    end
endmodule

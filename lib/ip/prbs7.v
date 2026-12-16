// Pseudo-random sequence with polynomial x^7 + x^6 + 1 and nonzero reset seed.
module prbs7(
    input wire clk,
    input wire rst,
    input wire enable,
    output reg [6:0] state
);
    always @(posedge clk) begin
        if (rst) begin
            state <= 7'h7f;
        end else begin
            if (enable) state <= {state[5:0],state[6]^state[5]};
        end
    end
endmodule

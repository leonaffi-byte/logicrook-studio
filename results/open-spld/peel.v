module top(
    input clk,
    input rst,
    input a,
    input b,
    output reg q_hi,
    output reg q_lo,
    output y
);
    always @(posedge clk or posedge rst) begin
        if (rst) begin
            q_hi <= 1'b0;
            q_lo <= 1'b1;
        end else begin
            q_hi <= q_hi ^ a;
            q_lo <= ~(q_lo & b);
        end
    end
    assign y = q_hi ^ q_lo ^ a;
endmodule

module top(
    input clk,
    input rst,
    input a,
    output reg q,
    output y
);
    always @(posedge clk or posedge rst) begin
        if (rst) q <= 1'b0;
        else q <= a ^ q;
    end
    assign y = ~a & q;
endmodule

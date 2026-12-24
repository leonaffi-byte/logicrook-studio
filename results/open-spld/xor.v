module top(
    input clk,
    input a,
    output reg [1:0] q
);
    always @(posedge clk) begin
        q[0] <= q[0] ^ a;
        q[1] <= q[1] ^ (q[0] & a);
    end
endmodule

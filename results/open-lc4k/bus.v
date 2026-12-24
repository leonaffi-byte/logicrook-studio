module top(input clk, a, b, en, output reg q, inout y);
    always @(posedge clk) q <= y ^ a;
    assign y = en ? (q & b) : 1'bz;
endmodule

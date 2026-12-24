module top(input a, b, e, clk, inout y, output reg q, output z);
    assign y = (e ^ a) ? b : 1'bz;
    always @(posedge clk) q <= y;
    assign z = y ^ a;
endmodule

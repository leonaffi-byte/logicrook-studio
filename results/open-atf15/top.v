module top(input a, b, e, clk, output y, output reg q, output z);
    assign y = e ? (a ^ b) : 1'bz;
    always @(posedge clk)
        q <= q ^ a;
    assign z = ~(a | b);
endmodule

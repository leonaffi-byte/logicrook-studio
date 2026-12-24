module top(input a, b, e, clk, output reg y, q, output z);
    reg p;
    always @(posedge clk or negedge e) if (!e) q <= 0; else q <= q ^ a;
    always @(posedge clk or posedge a) if (a) y <= 0; else y <= y ^ b;
    always @(posedge clk or posedge a) if (a) p <= 1; else p <= q ^ b;
    assign z = b ? p : 1'bz;
endmodule

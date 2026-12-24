module top(input a,b,e,clk, output reg y,q,z);
    always @(posedge clk) q <= b;
    always @(negedge clk) y <= e;
    always @(negedge a) z <= e ^ b;
endmodule

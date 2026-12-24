module top(input a,b,e,clk, output y, q, z);
    reg state;
    always @(posedge clk) state <= (state ^ a);
    assign y = a ^ b ^ e ^ state;
    assign z = e ? (a ^ b ^ state) : 1'bz;
    assign q = state & b;
endmodule

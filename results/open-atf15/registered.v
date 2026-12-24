module top(input a, b, clk, output reg q, output y);
    always @(posedge clk)
        q <= b ? 0 : q ^ a;
    assign y = a ^ b;
endmodule

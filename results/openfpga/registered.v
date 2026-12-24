module top(input a, input b, input clk, output reg y);
    always @(posedge clk)
        y <= a ^ b;
endmodule

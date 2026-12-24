module top(input clk, input a, input b, output reg [1:0] q, output y);
    always @(posedge clk)
        q <= q + {1'b0, a};
    assign y = (a & ~b) | (~a & b);
endmodule

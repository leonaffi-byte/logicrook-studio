module top(input clk, a, output reg [7:0] q);
    always @(posedge clk)
        q <= {q[6:0], a ^ q[7]};
endmodule

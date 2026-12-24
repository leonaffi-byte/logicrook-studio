module top(input clk, a, output reg [3:0] q);
    always @(posedge clk)
        q <= {q[2:0], a ^ q[3]};
endmodule

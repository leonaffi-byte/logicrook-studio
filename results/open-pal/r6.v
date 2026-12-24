module top(input clk, a, output reg [5:0] q);
    always @(posedge clk)
        q <= {q[4:0], a ^ q[5]};
endmodule

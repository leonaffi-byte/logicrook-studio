module top(input clk, output led);
    reg [151:0] q = 0;
    always @(posedge clk)
        q <= {q[150:0], ~q[151]};
    assign led = q[151];
endmodule

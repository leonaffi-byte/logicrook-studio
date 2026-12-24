module top(input clk, output led);
    reg [47:0] q = 0;
    always @(posedge clk)
        q <= {q[46:0], ~q[47]};
    assign led = q[47];
endmodule

module top(input clk, output led);
    reg [79:0] q = 0;
    always @(posedge clk)
        q <= {q[78:0], ~q[79]};
    assign led = q[79];
endmodule

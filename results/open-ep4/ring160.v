module top(input clk, output led);
    reg [159:0] q = 0;
    always @(posedge clk)
        q <= {q[158:0], ~q[159]};
    assign led = q[159];
endmodule

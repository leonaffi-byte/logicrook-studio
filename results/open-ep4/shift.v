module top(input clk, output led);
    reg [39:0] q = 0;
    always @(posedge clk)
        q <= {q[38:0], ~(q[39] ^ q[37])};
    assign led = q[39];
endmodule

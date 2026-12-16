module srl(input clk, input din, output dout);
    reg [31:0] q = 0;
    always @(posedge clk) q <= {q[30:0], din};
    assign dout = q[31];
endmodule

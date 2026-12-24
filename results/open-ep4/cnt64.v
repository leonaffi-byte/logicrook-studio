module top(input clk, output [7:0] led);
    reg [63:0] q = 64'd0;
    always @(posedge clk) q <= q + 64'd1;
    assign led = q[63:56];
endmodule

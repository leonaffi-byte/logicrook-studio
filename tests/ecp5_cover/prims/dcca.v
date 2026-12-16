// DCCA with a live clock enable
module top(input clk, input ce, input [1:0] d, output reg [1:0] q);
	initial q = 0;
	wire g;
	DCCA u (.CLKI(clk), .CE(ce), .CLKO(g));
	always @(posedge g) q[0] <= d[0];
	always @(posedge clk) q[1] <= d[1] ^ q[0];
endmodule

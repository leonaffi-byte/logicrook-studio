// DCSC with both clocks through DCCA
module top(input clk, x, input [1:0] sel, input ms, input [1:0] d, output reg [1:0] q);
	initial q = 0;
	wire g, a, b;
	DCCA c0 (.CLKI(clk), .CE(1'b1), .CLKO(a));
	DCCA c1 (.CLKI(x), .CE(1'b1), .CLKO(b));
	DCSC #(.DCSMODE("POS")) u (.CLK0(a), .CLK1(b), .SEL0(sel[0]), .SEL1(sel[1]), .MODESEL(ms), .DCSOUT(g));
	always @(posedge g) q[0] <= d[0];
	always @(posedge a) q[1] <= d[1] ^ q[0];
endmodule

// DCSC, clock selection
module top(input clk, x, input [1:0] sel, input ms, input [1:0] d, output reg [1:0] q);
	initial q = 0;
	wire g;
	DCSC #(.DCSMODE("POS")) u (.CLK0(clk), .CLK1(x), .SEL0(sel[0]), .SEL1(sel[1]), .MODESEL(ms), .DCSOUT(g));
	always @(posedge g) q[0] <= d[0];
	always @(posedge clk) q[1] <= d[1] ^ q[0];
endmodule

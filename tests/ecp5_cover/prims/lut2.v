// LUT2, INV by direct instance: Yosys models, no nextpnr cell
module top(input clk, input [1:0] a, output [1:0] y, output reg q);
	initial q = 0;
	LUT2 #(.INIT(4'h6)) u0 (.A(a[0]), .B(a[1]), .Z(y[0]));
	INV u1 (.A(a[0]), .Z(y[1]));
	always @(posedge clk) q <= y[0] ^ y[1];
endmodule

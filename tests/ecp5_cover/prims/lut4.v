// LUT4 by direct instance.
module top(input clk, input [3:0] a, output [1:0] y, output reg q);
	initial q = 0;
	LUT4 #(.INIT(16'h6996)) u0 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(y[0]));
	LUT4 #(.INIT(16'hCAFE)) u1 (.A(a[3]), .B(a[2]), .C(a[1]), .D(a[0]), .Z(y[1]));
	always @(posedge clk) q <= y[0] ^ y[1];
endmodule

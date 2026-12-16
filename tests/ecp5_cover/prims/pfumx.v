// PFUMX: a LUT5 from two LUT4s, direct instances
module top(input clk, input [4:0] a, output y, output reg q);
	initial q = 0;
	wire l0, l1;
	LUT4 #(.INIT(16'h8001)) u0 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l0));
	LUT4 #(.INIT(16'h6AC5)) u1 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l1));
	PFUMX m (.ALUT(l1), .BLUT(l0), .C0(a[4]), .Z(y));
	always @(posedge clk) q <= y;
endmodule

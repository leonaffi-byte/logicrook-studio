// L6MUX21: a LUT6 from four LUT4s, direct instances
module top(input clk, input [5:0] a, output y, output reg q);
	initial q = 0;
	wire [3:0] l; wire m0, m1;
	LUT4 #(.INIT(16'h8001)) u0 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l[0]));
	LUT4 #(.INIT(16'h6AC5)) u1 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l[1]));
	LUT4 #(.INIT(16'h1234)) u2 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l[2]));
	LUT4 #(.INIT(16'hF0E1)) u3 (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .Z(l[3]));
	PFUMX p0 (.ALUT(l[1]), .BLUT(l[0]), .C0(a[4]), .Z(m0));
	PFUMX p1 (.ALUT(l[3]), .BLUT(l[2]), .C0(a[4]), .Z(m1));
	L6MUX21 x (.D0(m0), .D1(m1), .SD(a[5]), .Z(y));
	always @(posedge clk) q <= y;
endmodule

// the vendor library's flip-flop primitives (FD1S3xx, FD1P3xx): Yosys maps them to TRELLIS_FF
module top(input clk, input [11:0] d, input sp, pd, cd, output [11:0] q);
	FD1S3AX a0 (.CK(clk), .D(d[0]), .Q(q[0]));
	FD1S3AY a1 (.CK(clk), .D(d[1]), .Q(q[1]));
	FD1S3BX a2 (.CK(clk), .D(d[2]), .PD(pd), .Q(q[2]));
	FD1S3DX a3 (.CK(clk), .D(d[3]), .CD(cd), .Q(q[3]));
	FD1S3IX a4 (.CK(clk), .D(d[4]), .CD(cd), .Q(q[4]));
	FD1S3JX a5 (.CK(clk), .D(d[5]), .PD(pd), .Q(q[5]));
	FD1P3AX b0 (.CK(clk), .SP(sp), .D(d[6]), .Q(q[6]));
	FD1P3AY b1 (.CK(clk), .SP(sp), .D(d[7]), .Q(q[7]));
	FD1P3BX b2 (.CK(clk), .SP(sp), .D(d[8]), .PD(pd), .Q(q[8]));
	FD1P3DX b3 (.CK(clk), .SP(sp), .D(d[9]), .CD(cd), .Q(q[9]));
	FD1P3IX b4 (.CK(clk), .SP(sp), .D(d[10]), .CD(cd), .Q(q[10]));
	FD1P3JX b5 (.CK(clk), .SP(sp), .D(d[11]), .PD(pd), .Q(q[11]));
endmodule

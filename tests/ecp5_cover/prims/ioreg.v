// registers in the I/O cell: IFS1P3xx, OFS1P3xx with IOB = TRUE
// pin: d[0] L1
// pin: d[1] L2
// pin: d[2] M1
// pin: d[3] M2
// pin: y[0] K4
// pin: y[1] K5
// pin: y[2] L4
// pin: y[3] L5
module top(input clk, input [3:0] d, input sp, cd, pd, output [3:0] y, output [3:0] r);
	wire [3:0] i;
	(* IOB = "TRUE" *) IFS1P3DX i0 (.SCLK(clk), .SP(sp), .D(d[0]), .CD(cd), .Q(i[0]));
	(* IOB = "TRUE" *) IFS1P3BX i1 (.SCLK(clk), .SP(sp), .D(d[1]), .PD(pd), .Q(i[1]));
	(* IOB = "TRUE" *) IFS1P3IX i2 (.SCLK(clk), .SP(sp), .D(d[2]), .CD(cd), .Q(i[2]));
	(* IOB = "TRUE" *) IFS1P3JX i3 (.SCLK(clk), .SP(sp), .D(d[3]), .PD(pd), .Q(i[3]));
	assign r = i;
	(* IOB = "TRUE" *) OFS1P3DX o0 (.SCLK(clk), .SP(sp), .D(i[0]), .CD(cd), .Q(y[0]));
	(* IOB = "TRUE" *) OFS1P3BX o1 (.SCLK(clk), .SP(sp), .D(i[1]), .PD(pd), .Q(y[1]));
	(* IOB = "TRUE" *) OFS1P3IX o2 (.SCLK(clk), .SP(sp), .D(i[2]), .CD(cd), .Q(y[2]));
	(* IOB = "TRUE" *) OFS1P3JX o3 (.SCLK(clk), .SP(sp), .D(i[3]), .PD(pd), .Q(y[3]));
endmodule

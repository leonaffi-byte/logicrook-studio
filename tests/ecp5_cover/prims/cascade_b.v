// MULT18X18D: cascade of both shift chains between neighbours (SROA, SROB to SRIA, SRIB). nextpnr's documentation says cascades are not supported
module top(input clk, input ce, input rst, input [17:0] a, b, sa, output [7:0] p0, p1);
	wire [17:0] sroa, srob;
	wire [35:0] q0, q1;
	(* BEL = "X22/Y13/MULT18_0" *) MULT18X18D #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0"), .REG_INPUTA_CE("CE0"), .REG_INPUTB_CE("CE0"), .REG_INPUTA_RST("RST0"), .REG_INPUTB_RST("RST0"), .SOURCEB_MODE("B_SHIFT"), .RESETMODE("SYNC"), .GSR("DISABLED")) m0 (
		.A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]), .A5(a[5]), .A6(a[6]), .A7(a[7]), .A8(a[8]), .A9(a[9]), .A10(a[10]), .A11(a[11]), .A12(a[12]), .A13(a[13]), .A14(a[14]), .A15(a[15]), .A16(a[16]), .A17(a[17]),
		.B0(b[0]), .B1(b[1]), .B2(b[2]), .B3(b[3]), .B4(b[4]), .B5(b[5]), .B6(b[6]), .B7(b[7]), .B8(b[8]), .B9(b[9]), .B10(b[10]), .B11(b[11]), .B12(b[12]), .B13(b[13]), .B14(b[14]), .B15(b[15]), .B16(b[16]), .B17(b[17]),
		.CLK0(clk), .CE0(ce), .RST0(rst), .SIGNEDA(1'b0), .SIGNEDB(1'b0), .SOURCEA(1'b0), .SOURCEB(1'b0),
		.SROA0(sroa[0]), .SROA1(sroa[1]), .SROA2(sroa[2]), .SROA3(sroa[3]), .SROA4(sroa[4]), .SROA5(sroa[5]), .SROA6(sroa[6]), .SROA7(sroa[7]), .SROA8(sroa[8]), .SROA9(sroa[9]), .SROA10(sroa[10]), .SROA11(sroa[11]), .SROA12(sroa[12]), .SROA13(sroa[13]), .SROA14(sroa[14]), .SROA15(sroa[15]), .SROA16(sroa[16]), .SROA17(sroa[17]),
		.SROB0(srob[0]), .SROB1(srob[1]), .SROB2(srob[2]), .SROB3(srob[3]), .SROB4(srob[4]), .SROB5(srob[5]), .SROB6(srob[6]), .SROB7(srob[7]), .SROB8(srob[8]), .SROB9(srob[9]), .SROB10(srob[10]), .SROB11(srob[11]), .SROB12(srob[12]), .SROB13(srob[13]), .SROB14(srob[14]), .SROB15(srob[15]), .SROB16(srob[16]), .SROB17(srob[17]),
		.P0(q0[0]), .P1(q0[1]), .P2(q0[2]), .P3(q0[3]), .P4(q0[4]), .P5(q0[5]), .P6(q0[6]), .P7(q0[7]));
	(* BEL = "X23/Y13/MULT18_1" *) MULT18X18D #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0"), .REG_INPUTA_CE("CE0"), .REG_INPUTB_CE("CE0"), .REG_INPUTA_RST("RST0"), .REG_INPUTB_RST("RST0"), .SOURCEB_MODE("B_SHIFT"), .RESETMODE("SYNC"), .GSR("DISABLED")) m1 (
		.SRIA0(sroa[0]), .SRIA1(sroa[1]), .SRIA2(sroa[2]), .SRIA3(sroa[3]), .SRIA4(sroa[4]), .SRIA5(sroa[5]), .SRIA6(sroa[6]), .SRIA7(sroa[7]), .SRIA8(sroa[8]), .SRIA9(sroa[9]), .SRIA10(sroa[10]), .SRIA11(sroa[11]), .SRIA12(sroa[12]), .SRIA13(sroa[13]), .SRIA14(sroa[14]), .SRIA15(sroa[15]), .SRIA16(sroa[16]), .SRIA17(sroa[17]),
		.SRIB0(srob[0]), .SRIB1(srob[1]), .SRIB2(srob[2]), .SRIB3(srob[3]), .SRIB4(srob[4]), .SRIB5(srob[5]), .SRIB6(srob[6]), .SRIB7(srob[7]), .SRIB8(srob[8]), .SRIB9(srob[9]), .SRIB10(srob[10]), .SRIB11(srob[11]), .SRIB12(srob[12]), .SRIB13(srob[13]), .SRIB14(srob[14]), .SRIB15(srob[15]), .SRIB16(srob[16]), .SRIB17(srob[17]),
		.CLK0(clk), .CE0(ce), .RST0(rst), .SIGNEDA(1'b0), .SIGNEDB(1'b0), .SOURCEA(1'b1), .SOURCEB(1'b1),
		.P0(q1[0]), .P1(q1[1]), .P2(q1[2]), .P3(q1[3]), .P4(q1[4]), .P5(q1[5]), .P6(q1[6]), .P7(q1[7]));
	assign p0 = q0[7:0], p1 = q1[7:0];
endmodule

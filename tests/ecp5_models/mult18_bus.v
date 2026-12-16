// mult18_bus.v (ISC): MULT18X18D with buses instead of its single-bit pins, for the ECP5 model tests (run.sh). Synthesis only.
`ifdef SYNTHESIS
module mult18_bus #(parameter REG_INPUTA_CLK = "NONE", REG_INPUTA_CE = "CE0", REG_INPUTA_RST = "RST0", REG_INPUTB_CLK = "NONE", REG_INPUTB_CE = "CE0",
	REG_INPUTB_RST = "RST0", REG_PIPELINE_CLK = "NONE", REG_PIPELINE_CE = "CE0", REG_PIPELINE_RST = "RST0", REG_OUTPUT_CLK = "NONE", REG_OUTPUT_CE = "CE0",
	REG_OUTPUT_RST = "RST0", RESETMODE = "SYNC", SOURCEB_MODE = "B_SHIFT")
	(input [17:0] a, b, c, input [3:0] clk, ce, rst, input sa, sb, sra, srb, input [17:0] sria, srib, output [35:0] p, output [17:0] roa, rob, roc, sroa, srob, output sp);
	MULT18X18D #(.REG_INPUTA_CLK(REG_INPUTA_CLK), .REG_INPUTA_CE(REG_INPUTA_CE), .REG_INPUTA_RST(REG_INPUTA_RST), .REG_INPUTB_CLK(REG_INPUTB_CLK),
		.REG_INPUTB_CE(REG_INPUTB_CE), .REG_INPUTB_RST(REG_INPUTB_RST), .REG_PIPELINE_CLK(REG_PIPELINE_CLK), .REG_PIPELINE_CE(REG_PIPELINE_CE),
		.REG_PIPELINE_RST(REG_PIPELINE_RST), .REG_OUTPUT_CLK(REG_OUTPUT_CLK), .REG_OUTPUT_CE(REG_OUTPUT_CE), .REG_OUTPUT_RST(REG_OUTPUT_RST),
		.RESETMODE(RESETMODE), .SOURCEB_MODE(SOURCEB_MODE), .GSR("DISABLED")) m (
		.A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]), .A5(a[5]), .A6(a[6]), .A7(a[7]), .A8(a[8]), .A9(a[9]), .A10(a[10]), .A11(a[11]), .A12(a[12]), .A13(a[13]), .A14(a[14]), .A15(a[15]), .A16(a[16]), .A17(a[17]),
		.B0(b[0]), .B1(b[1]), .B2(b[2]), .B3(b[3]), .B4(b[4]), .B5(b[5]), .B6(b[6]), .B7(b[7]), .B8(b[8]), .B9(b[9]), .B10(b[10]), .B11(b[11]), .B12(b[12]), .B13(b[13]), .B14(b[14]), .B15(b[15]), .B16(b[16]), .B17(b[17]),
		.C0(c[0]), .C1(c[1]), .C2(c[2]), .C3(c[3]), .C4(c[4]), .C5(c[5]), .C6(c[6]), .C7(c[7]), .C8(c[8]), .C9(c[9]), .C10(c[10]), .C11(c[11]), .C12(c[12]), .C13(c[13]), .C14(c[14]), .C15(c[15]), .C16(c[16]), .C17(c[17]),
		.CLK0(clk[0]), .CLK1(clk[1]), .CLK2(clk[2]), .CLK3(clk[3]), .CE0(ce[0]), .CE1(ce[1]), .CE2(ce[2]), .CE3(ce[3]), .RST0(rst[0]), .RST1(rst[1]), .RST2(rst[2]), .RST3(rst[3]),
		.SIGNEDA(sa), .SIGNEDB(sb), .SOURCEA(sra), .SOURCEB(srb),
		.SRIA0(sria[0]), .SRIA1(sria[1]), .SRIA2(sria[2]), .SRIA3(sria[3]), .SRIA4(sria[4]), .SRIA5(sria[5]), .SRIA6(sria[6]), .SRIA7(sria[7]), .SRIA8(sria[8]), .SRIA9(sria[9]), .SRIA10(sria[10]), .SRIA11(sria[11]), .SRIA12(sria[12]), .SRIA13(sria[13]), .SRIA14(sria[14]), .SRIA15(sria[15]), .SRIA16(sria[16]), .SRIA17(sria[17]),
		.SRIB0(srib[0]), .SRIB1(srib[1]), .SRIB2(srib[2]), .SRIB3(srib[3]), .SRIB4(srib[4]), .SRIB5(srib[5]), .SRIB6(srib[6]), .SRIB7(srib[7]), .SRIB8(srib[8]), .SRIB9(srib[9]), .SRIB10(srib[10]), .SRIB11(srib[11]), .SRIB12(srib[12]), .SRIB13(srib[13]), .SRIB14(srib[14]), .SRIB15(srib[15]), .SRIB16(srib[16]), .SRIB17(srib[17]),
		.P0(p[0]), .P1(p[1]), .P2(p[2]), .P3(p[3]), .P4(p[4]), .P5(p[5]), .P6(p[6]), .P7(p[7]), .P8(p[8]), .P9(p[9]), .P10(p[10]), .P11(p[11]), .P12(p[12]), .P13(p[13]), .P14(p[14]), .P15(p[15]), .P16(p[16]), .P17(p[17]),
		.P18(p[18]), .P19(p[19]), .P20(p[20]), .P21(p[21]), .P22(p[22]), .P23(p[23]), .P24(p[24]), .P25(p[25]), .P26(p[26]), .P27(p[27]), .P28(p[28]), .P29(p[29]), .P30(p[30]), .P31(p[31]), .P32(p[32]), .P33(p[33]), .P34(p[34]), .P35(p[35]),
		.ROA0(roa[0]), .ROA1(roa[1]), .ROA2(roa[2]), .ROA3(roa[3]), .ROA4(roa[4]), .ROA5(roa[5]), .ROA6(roa[6]), .ROA7(roa[7]), .ROA8(roa[8]), .ROA9(roa[9]), .ROA10(roa[10]), .ROA11(roa[11]), .ROA12(roa[12]), .ROA13(roa[13]), .ROA14(roa[14]), .ROA15(roa[15]), .ROA16(roa[16]), .ROA17(roa[17]),
		.ROB0(rob[0]), .ROB1(rob[1]), .ROB2(rob[2]), .ROB3(rob[3]), .ROB4(rob[4]), .ROB5(rob[5]), .ROB6(rob[6]), .ROB7(rob[7]), .ROB8(rob[8]), .ROB9(rob[9]), .ROB10(rob[10]), .ROB11(rob[11]), .ROB12(rob[12]), .ROB13(rob[13]), .ROB14(rob[14]), .ROB15(rob[15]), .ROB16(rob[16]), .ROB17(rob[17]),
		.ROC0(roc[0]), .ROC1(roc[1]), .ROC2(roc[2]), .ROC3(roc[3]), .ROC4(roc[4]), .ROC5(roc[5]), .ROC6(roc[6]), .ROC7(roc[7]), .ROC8(roc[8]), .ROC9(roc[9]), .ROC10(roc[10]), .ROC11(roc[11]), .ROC12(roc[12]), .ROC13(roc[13]), .ROC14(roc[14]), .ROC15(roc[15]), .ROC16(roc[16]), .ROC17(roc[17]),
		.SROA0(sroa[0]), .SROA1(sroa[1]), .SROA2(sroa[2]), .SROA3(sroa[3]), .SROA4(sroa[4]), .SROA5(sroa[5]), .SROA6(sroa[6]), .SROA7(sroa[7]), .SROA8(sroa[8]), .SROA9(sroa[9]), .SROA10(sroa[10]), .SROA11(sroa[11]), .SROA12(sroa[12]), .SROA13(sroa[13]), .SROA14(sroa[14]), .SROA15(sroa[15]), .SROA16(sroa[16]), .SROA17(sroa[17]),
		.SROB0(srob[0]), .SROB1(srob[1]), .SROB2(srob[2]), .SROB3(srob[3]), .SROB4(srob[4]), .SROB5(srob[5]), .SROB6(srob[6]), .SROB7(srob[7]), .SROB8(srob[8]), .SROB9(srob[9]), .SROB10(srob[10]), .SROB11(srob[11]), .SROB12(srob[12]), .SROB13(srob[13]), .SROB14(srob[14]), .SROB15(srob[15]), .SROB16(srob[16]), .SROB17(srob[17]),
		.SIGNEDP(sp));
endmodule
`endif

// ECP5_MULT18 simulation model (ISC): the 18x18 multiplier of the ECP5 DSP in netlists decompiled by
// tools/ecp_vlog_run.py, which sets the parameters by defparam from the configuration (MODE, registers, B source mode, the
// constants the CIB ties to unrouted inputs: TIE_MASK / TIE_VAL, bit order as DSP_IN in ecp_vlog_run.py).
// Modelled: MULT18X18D with or without input registers (A, B, C), pipeline and output registers, each with its clock
// (REG_*_CLK), clock enable (REG_*_CE) and reset (REG_*_RST; RESETMODE: SYNC on the clock and over the clock enable, ASYNC at
// once; the registers start at zero); SIGNEDA / SIGNEDB select signed operands, SOURCEA / SOURCEB = 1 take the operand from
// the shift-in chain (SRIA / SRIB) before the input register, ROx and SROx are the input registers' outputs. MODE NONE: unused
// (wires only pass by it), outputs X. Stops the simulation with an error: SOURCEB_MODE other than B_SHIFT, CLKn_DIV disabled, and
// signedness that changes while the operands are registered (where its own register belongs is not known here). The
// order of the stages rests on the names in nextpnr and Yosys and on tests/ecp5_models, not on a chip. No model of the
// ALU54B: its opcodes' meaning is not in nextpnr, Yosys or Trellis (results/ecp5-verify.md); ecp_vlog_run.py stops there.
module ECP5_MULT18(
	input A0, A1, A2, A3, A4, A5, A6, A7, A8, A9, A10, A11, A12, A13, A14, A15, A16, A17,
	input B0, B1, B2, B3, B4, B5, B6, B7, B8, B9, B10, B11, B12, B13, B14, B15, B16, B17,
	input C0, C1, C2, C3, C4, C5, C6, C7, C8, C9, C10, C11, C12, C13, C14, C15, C16, C17,
	input SIGNEDA, SIGNEDB, SOURCEA, SOURCEB, CE0, CE1, CE2, CE3, CLK0, CLK1, CLK2, CLK3, RST0, RST1, RST2, RST3,
	input SRIA0, SRIA1, SRIA2, SRIA3, SRIA4, SRIA5, SRIA6, SRIA7, SRIA8, SRIA9, SRIA10, SRIA11, SRIA12, SRIA13, SRIA14, SRIA15, SRIA16, SRIA17,
	input SRIB0, SRIB1, SRIB2, SRIB3, SRIB4, SRIB5, SRIB6, SRIB7, SRIB8, SRIB9, SRIB10, SRIB11, SRIB12, SRIB13, SRIB14, SRIB15, SRIB16, SRIB17,
	output P0, P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11, P12, P13, P14, P15, P16, P17,
	output P18, P19, P20, P21, P22, P23, P24, P25, P26, P27, P28, P29, P30, P31, P32, P33, P34, P35,
	output ROA0, ROA1, ROA2, ROA3, ROA4, ROA5, ROA6, ROA7, ROA8, ROA9, ROA10, ROA11, ROA12, ROA13, ROA14, ROA15, ROA16, ROA17,
	output ROB0, ROB1, ROB2, ROB3, ROB4, ROB5, ROB6, ROB7, ROB8, ROB9, ROB10, ROB11, ROB12, ROB13, ROB14, ROB15, ROB16, ROB17,
	output ROC0, ROC1, ROC2, ROC3, ROC4, ROC5, ROC6, ROC7, ROC8, ROC9, ROC10, ROC11, ROC12, ROC13, ROC14, ROC15, ROC16, ROC17,
	output SROA0, SROA1, SROA2, SROA3, SROA4, SROA5, SROA6, SROA7, SROA8, SROA9, SROA10, SROA11, SROA12, SROA13, SROA14, SROA15, SROA16, SROA17,
	output SROB0, SROB1, SROB2, SROB3, SROB4, SROB5, SROB6, SROB7, SROB8, SROB9, SROB10, SROB11, SROB12, SROB13, SROB14, SROB15, SROB16, SROB17,
	output SIGNEDP
);
	parameter MODE = "MULT18X18D";
	parameter [8*4-1:0] REG_INPUTA_CLK = "NONE", REG_INPUTA_CE = "CE0", REG_INPUTA_RST = "RST0";
	parameter [8*4-1:0] REG_INPUTB_CLK = "NONE", REG_INPUTB_CE = "CE0", REG_INPUTB_RST = "RST0";
	parameter [8*4-1:0] REG_INPUTC_CLK = "NONE", REG_INPUTC_CE = "CE0", REG_INPUTC_RST = "RST0";
	parameter [8*4-1:0] REG_PIPELINE_CLK = "NONE", REG_PIPELINE_CE = "CE0", REG_PIPELINE_RST = "RST0";
	parameter [8*4-1:0] REG_OUTPUT_CLK = "NONE", REG_OUTPUT_CE = "CE0", REG_OUTPUT_RST = "RST0";
	parameter SOURCEB_MODE = "B_SHIFT";
	parameter CIBOUT_BYP = "ON";
	parameter RESETMODE = "SYNC";
	parameter GSR = "ENABLED";
	parameter CLK0_DIV = "ENABLED", CLK1_DIV = "ENABLED", CLK2_DIV = "ENABLED", CLK3_DIV = "ENABLED";
	parameter [105:0] TIE_MASK = 0;
	parameter [105:0] TIE_VAL = 0;

	initial
		if (MODE != "NONE" && (MODE != "MULT18X18D" || SOURCEB_MODE != "B_SHIFT" || CLK0_DIV != "ENABLED" || CLK1_DIV != "ENABLED" ||
		    CLK2_DIV != "ENABLED" || CLK3_DIV != "ENABLED"))
			$fatal(1, "ECP5_MULT18 %m: configuration not modelled (MODE %s, SOURCEB_MODE %s, a clock divider disabled)", MODE, SOURCEB_MODE);

	wire [105:0] raw = {SRIB17, SRIB16, SRIB15, SRIB14, SRIB13, SRIB12, SRIB11, SRIB10, SRIB9, SRIB8, SRIB7, SRIB6, SRIB5, SRIB4, SRIB3, SRIB2, SRIB1, SRIB0,
		SRIA17, SRIA16, SRIA15, SRIA14, SRIA13, SRIA12, SRIA11, SRIA10, SRIA9, SRIA8, SRIA7, SRIA6, SRIA5, SRIA4, SRIA3, SRIA2, SRIA1, SRIA0,
		RST3, RST2, RST1, RST0, CLK3, CLK2, CLK1, CLK0, CE3, CE2, CE1, CE0, SOURCEB, SOURCEA, SIGNEDB, SIGNEDA,
		C17, C16, C15, C14, C13, C12, C11, C10, C9, C8, C7, C6, C5, C4, C3, C2, C1, C0,
		B17, B16, B15, B14, B13, B12, B11, B10, B9, B8, B7, B6, B5, B4, B3, B2, B1, B0,
		A17, A16, A15, A14, A13, A12, A11, A10, A9, A8, A7, A6, A5, A4, A3, A2, A1, A0};
	wire [105:0] p = (raw & ~TIE_MASK) | (TIE_VAL & TIE_MASK);
	wire sa = p[54], sb = p[55];
	wire [3:0] ce = p[61:58], clk = p[65:62], rst = p[69:66];
	wire [17:0] ina = p[56] ? p[87:70] : p[17:0], inb = p[57] ? p[105:88] : p[35:18], inc = p[53:36];
	wire [17:0] a, b, c;
	wire [35:0] pipe, out;
	localparam INREG = REG_INPUTA_CLK != "NONE" || REG_INPUTB_CLK != "NONE";
	always @(sa or sb)
		if (MODE != "NONE" && INREG && $time > 0) $fatal(1, "ECP5_MULT18 %m: signedness changes with registered operands, not modelled");
	ecp5_mult18_reg #(18, REG_INPUTA_CLK, REG_INPUTA_CE, REG_INPUTA_RST, RESETMODE) ra (clk, ce, rst, ina, a);
	ecp5_mult18_reg #(18, REG_INPUTB_CLK, REG_INPUTB_CE, REG_INPUTB_RST, RESETMODE) rb (clk, ce, rst, inb, b);
	ecp5_mult18_reg #(18, REG_INPUTC_CLK, REG_INPUTC_CE, REG_INPUTC_RST, RESETMODE) rc (clk, ce, rst, inc, c);
	wire signed [18:0] ea = {sa & a[17], a}, eb = {sb & b[17], b};
	wire signed [37:0] prod = ea * eb;
	ecp5_mult18_reg #(36, REG_PIPELINE_CLK, REG_PIPELINE_CE, REG_PIPELINE_RST, RESETMODE) rp (clk, ce, rst, prod[35:0], pipe);
	ecp5_mult18_reg #(36, REG_OUTPUT_CLK, REG_OUTPUT_CE, REG_OUTPUT_RST, RESETMODE) ro (clk, ce, rst, pipe, out);
	assign {P35, P34, P33, P32, P31, P30, P29, P28, P27, P26, P25, P24, P23, P22, P21, P20, P19, P18,
		P17, P16, P15, P14, P13, P12, P11, P10, P9, P8, P7, P6, P5, P4, P3, P2, P1, P0} = MODE == "NONE" ? 36'bx : out;
	assign {ROA17, ROA16, ROA15, ROA14, ROA13, ROA12, ROA11, ROA10, ROA9, ROA8, ROA7, ROA6, ROA5, ROA4, ROA3, ROA2, ROA1, ROA0} = a;
	assign {ROB17, ROB16, ROB15, ROB14, ROB13, ROB12, ROB11, ROB10, ROB9, ROB8, ROB7, ROB6, ROB5, ROB4, ROB3, ROB2, ROB1, ROB0} = b;
	assign {ROC17, ROC16, ROC15, ROC14, ROC13, ROC12, ROC11, ROC10, ROC9, ROC8, ROC7, ROC6, ROC5, ROC4, ROC3, ROC2, ROC1, ROC0} = c;
	assign {SROA17, SROA16, SROA15, SROA14, SROA13, SROA12, SROA11, SROA10, SROA9, SROA8, SROA7, SROA6, SROA5, SROA4, SROA3, SROA2, SROA1, SROA0} = a;
	assign {SROB17, SROB16, SROB15, SROB14, SROB13, SROB12, SROB11, SROB10, SROB9, SROB8, SROB7, SROB6, SROB5, SROB4, SROB3, SROB2, SROB1, SROB0} = b;
	assign SIGNEDP = sa | sb;
endmodule

// one register stage of the multiplier: CLK "NONE" passes d through
module ecp5_mult18_reg #(parameter W = 18, parameter [8*4-1:0] CLK = "NONE", CE = "CE0", RST = "RST0", parameter RESETMODE = "SYNC")
	(input [3:0] clk, ce, rst, input [W-1:0] d, output [W-1:0] q);
	wire c = clk[CLK[3:0]], e = ce[CE[3:0]], r = rst[RST[3:0]];	// the digit of "CLK2", "CE2", "RST2"
	reg [W-1:0] v = 0;
	generate
		if (CLK == "NONE") assign q = d;
		else begin
			assign q = v;
			if (RESETMODE == "ASYNC") begin
				always @(posedge c or posedge r) if (r) v <= 0; else if (e) v <= d;
			end else begin
				always @(posedge c) if (r) v <= 0; else if (e) v <= d;
			end
		end
	endgenerate
endmodule

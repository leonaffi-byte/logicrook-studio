// MACHXO_SLICE for the formal check (ISC, scripts/equiv_machxo.sh), read with Yosys' cells_sim_xo2.v and lib/ecp5/formal_cells.v. Same function as
// tools/machxo_slice_sim.v without what Yosys' SAT passes have no model for: scripts/equiv_machxo.py connects every input (an unrouted one to the value
// the part reads there), distributed RAM is cut out and the RAMW slice only passes its address and data. Flip-flops are Yosys' TRELLIS_FF, which starts
// at REGSET: the netlist has the same cell, so the global reset (compared as a setting) needs no model.
module MACHXO_SLICE(
	input A0, B0, C0, D0, A1, B1, C1, D1, M0, M1, FCI, FXA, FXB, CLK, LSR, CE, DI0, DI1, WD0, WD1,
	input WAD0, WAD1, WAD2, WAD3, WRE, WCK,
	output F0, Q0, F1, Q1, FCO, OFX0, OFX1, WDO0, WDO1, WDO2, WDO3, WADO0, WADO1, WADO2, WADO3
);
	parameter MODE = "LOGIC";
	parameter GSR = "ENABLED";
	parameter SRMODE = "LSR_OVER_CE";
	parameter [127:0] CEMUX = "CE";
	parameter CLKMUX = "CLK";
	parameter LSRMUX = "LSR";
	parameter LSRONMUX = "LSRMUX";
	parameter [15:0] LUT0_INITVAL = 16'hFFFF;
	parameter [15:0] LUT1_INITVAL = 16'hFFFF;
	parameter REG0_SD = "1";
	parameter REG1_SD = "1";
	parameter REG0_REGSET = "SET";
	parameter REG1_REGSET = "SET";
	parameter REGMODE = "FF";
	parameter CCU2_INJECT1_0 = "YES";
	parameter CCU2_INJECT1_1 = "YES";
	parameter WREMUX = "INV";
	parameter WCKMUX = "CLK";

	generate
		if (MODE == "CCU2") begin: ccu2_mode
			CCU2D #(.INIT0(LUT0_INITVAL), .INIT1(LUT1_INITVAL), .INJECT1_0(CCU2_INJECT1_0), .INJECT1_1(CCU2_INJECT1_1))
				ccu2 (.CIN(FCI), .A0(A0), .B0(B0), .C0(C0), .D0(D0), .A1(A1), .B1(B1), .C1(C1), .D1(D1), .S0(F0), .S1(F1), .COUT(FCO));
		end else begin: logic_mode
			LUT4 #(.INIT(LUT0_INITVAL)) lut0 (.A(A0), .B(B0), .C(C0), .D(D0), .Z(F0));
			LUT4 #(.INIT(LUT1_INITVAL)) lut1 (.A(A1), .B(B1), .C(C1), .D(D1), .Z(F1));
			assign FCO = 1'bx;
		end
	endgenerate
	PFUMX lut5 (.ALUT(F1), .BLUT(F0), .C0(M0), .Z(OFX0));
	L6MUX21 lut6 (.D0(FXA), .D1(FXB), .SD(M1), .Z(OFX1));
	assign {WDO0, WDO1, WDO2, WDO3, WADO0, WADO1, WADO2, WADO3} = {A1, B1, C1, D1, A0, B0, C0, D0};

	wire clk = (CLKMUX == "INV" || CLKMUX == "1") ? ~CLK : CLK;
	wire ce = (CEMUX == "INV" || CEMUX == "0") ? ~CE : CE;
	wire lsr = LSRONMUX == "0" ? 1'b0 : LSRMUX == "INV" ? ~LSR : LSR;
	TRELLIS_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(REG0_REGSET), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"))
		ff0 (.CLK(clk), .LSR(lsr), .CE(ce), .DI(REG0_SD == "1" ? DI0 : M0), .M(1'b0), .Q(Q0));
	TRELLIS_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(REG1_REGSET), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"))
		ff1 (.CLK(clk), .LSR(lsr), .CE(ce), .DI(REG1_SD == "1" ? DI1 : M1), .M(1'b0), .Q(Q1));
endmodule

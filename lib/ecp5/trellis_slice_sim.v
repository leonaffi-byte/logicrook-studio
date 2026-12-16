// TRELLIS_SLICE simulation model (ISC) for netlists decompiled by Project Trellis' ecp_vlog (its ECP5_SLICE wraps this
// cell, which Yosys' ECP5 library no longer has). Built from Yosys' cells_sim.v: LUT4, CCU2C, PFUMX, L6MUX21, TRELLIS_FF.
// One slice: two LUT4s (MODE LOGIC) or a two-bit carry (MODE CCU2), the LUT5/LUT6+ muxes, two flip-flops whose input
// is DI (from the slice's LUTs) for REGn_SD = "1" or M for "0". A LUT input mux set to "1" ties the input high.
// MODE DPRAM / RAMW: distributed RAM (16x1 per LUT; the RAMW slice passes write data and address). Other modes stop
// the simulation with an error.
module TRELLIS_SLICE(
	input A0, B0, C0, D0, A1, B1, C1, D1, M0, M1, FCI, FXA, FXB, CLK, LSR, CE, DI0, DI1, WD0, WD1,
	input WAD0, WAD1, WAD2, WAD3, WRE, WCK,
	output F0, Q0, F1, Q1, FCO, OFX0, OFX1, WDO0, WDO1, WDO2, WDO3, WADO0, WADO1, WADO2, WADO3
);
	parameter MODE = "LOGIC";
	parameter GSR = "ENABLED";
	parameter SRMODE = "LSR_OVER_CE";
	parameter [127:0] CEMUX = "1";
	parameter CLKMUX = "CLK";
	parameter LSRMUX = "LSR";
	parameter [15:0] LUT0_INITVAL = 16'h0000;
	parameter [15:0] LUT1_INITVAL = 16'h0000;
	parameter REG0_SD = "0";
	parameter REG1_SD = "0";
	parameter REG0_REGSET = "RESET";
	parameter REG1_REGSET = "RESET";
	parameter [127:0] REG0_LSRMODE = "LSR";
	parameter [127:0] REG1_LSRMODE = "LSR";
	parameter [127:0] CCU2_INJECT1_0 = "NO";
	parameter [127:0] CCU2_INJECT1_1 = "NO";
	parameter WREMUX = "WRE";
	parameter WCKMUX = "WCK";
	parameter A0MUX = "A0";
	parameter A1MUX = "A1";
	parameter B0MUX = "B0";
	parameter B1MUX = "B1";
	parameter C0MUX = "C0";
	parameter C1MUX = "C1";
	parameter D0MUX = "D0";
	parameter D1MUX = "D1";

	wire a0 = A0MUX == "1" ? 1'b1 : A0, b0 = B0MUX == "1" ? 1'b1 : B0, c0 = C0MUX == "1" ? 1'b1 : C0, d0 = D0MUX == "1" ? 1'b1 : D0;
	wire a1 = A1MUX == "1" ? 1'b1 : A1, b1 = B1MUX == "1" ? 1'b1 : B1, c1 = C1MUX == "1" ? 1'b1 : C1, d1 = D1MUX == "1" ? 1'b1 : D1;

	generate
		if (MODE == "LOGIC") begin: logic_mode
			LUT4 #(.INIT(LUT0_INITVAL)) lut0 (.A(a0), .B(b0), .C(c0), .D(d0), .Z(F0));
			LUT4 #(.INIT(LUT1_INITVAL)) lut1 (.A(a1), .B(b1), .C(c1), .D(d1), .Z(F1));
			assign FCO = 1'bx;
		end else if (MODE == "CCU2") begin: ccu2_mode
			CCU2C #(.INIT0(LUT0_INITVAL), .INIT1(LUT1_INITVAL), .INJECT1_0(CCU2_INJECT1_0), .INJECT1_1(CCU2_INJECT1_1))
				ccu2 (.CIN(FCI), .A0(a0), .B0(b0), .C0(c0), .D0(d0), .A1(a1), .B1(b1), .C1(c1), .D1(d1), .S0(F0), .S1(F1),
				.COUT(FCO));
		end else if (MODE == "DPRAM") begin: dpram_mode	// two 16x1 RAMs, as Yosys' TRELLIS_COMB (nextpnr's model)
			// contents in LUT order (A = address bit 0 of the LUT), the RAM's address is {A, C, B, D} (nextpnr cells.cc dram_to_comb)
			function [15:0] by_ram_address(input [15:0] k);
				integer i;
				for (i = 0; i < 16; i = i + 1) by_ram_address[{i[0], i[2], i[1], i[3]}] = k[i];
			endfunction
			reg [15:0] ram0 = by_ram_address(LUT0_INITVAL), ram1 = by_ram_address(LUT1_INITVAL);
			wire wck = WCKMUX == "INV" ? ~WCK : WCK;
			wire wre = WREMUX == "INV" ? ~WRE : WREMUX == "1" ? 1'b1 : WREMUX == "0" ? 1'b0 : WRE;
			always @(posedge wck)
				if (wre) begin
					ram0[{WAD3, WAD2, WAD1, WAD0}] <= WD0;
					ram1[{WAD3, WAD2, WAD1, WAD0}] <= WD1;
				end
			assign F0 = ram0[{a0, c0, b0, d0}], F1 = ram1[{a1, c1, b1, d1}], FCO = 1'bx;
		end else if (MODE == "RAMW") begin: ramw_mode	// write data and address for the DPRAM slices (nextpnr arch.cc)
			assign {F0, F1, FCO} = 3'bx;
		end else begin: unsupported
			initial $fatal(1, "TRELLIS_SLICE %m: MODE %s not modelled", MODE);
		end
	endgenerate
	PFUMX lut5 (.ALUT(F1), .BLUT(F0), .C0(M0), .Z(OFX0));
	L6MUX21 lut6 (.D0(FXA), .D1(FXB), .SD(M1), .Z(OFX1));
	assign {WDO0, WDO1, WDO2, WDO3, WADO0, WADO1, WADO2, WADO3} = MODE == "RAMW" ? {c1, a1, d1, b1, d0, b0, c0, a0} : 8'bx;

`ifdef SYNTHESIS
`define ECP5_SLICE_FF TRELLIS_FF	// the formal check: lib/ecp5/formal_cells.v
`else
`define ECP5_SLICE_FF ecp5_slice_ff
`endif
	`ECP5_SLICE_FF #(.GSR(GSR), .CEMUX(CEMUX), .CLKMUX(CLKMUX), .LSRMUX(LSRMUX), .SRMODE(SRMODE), .REGSET(REG0_REGSET),
		.LSRMODE(REG0_LSRMODE)) ff0 (.CLK(CLK), .LSR(LSR), .CE(CE), .DI(REG0_SD == "1" ? DI0 : M0), .M(M0), .Q(Q0));
	`ECP5_SLICE_FF #(.GSR(GSR), .CEMUX(CEMUX), .CLKMUX(CLKMUX), .LSRMUX(LSRMUX), .SRMODE(SRMODE), .REGSET(REG1_REGSET),
		.LSRMODE(REG1_LSRMODE)) ff1 (.CLK(CLK), .LSR(LSR), .CE(CE), .DI(REG1_SD == "1" ? DI1 : M1), .M(M1), .Q(Q1));
endmodule

`ifndef SYNTHESIS
// Yosys' TRELLIS_FF that keeps its start value at an edge at time 0 with an unknown input. An inverted clock goes from x to 1 at time 0, which counts
// as a rising edge. On the testbench's clock the RTL has the same edge (x to 0) and the input is known by then: both take it. On a clock made by a
// flip-flop that starts at 0 the RTL has no edge, while here it comes before the inputs have settled: Yosys' model stores z. An edge at time 0 with a
// known input on such a clock would still be taken here: the check then fails, it hides nothing.
module ecp5_slice_ff(input CLK, LSR, CE, DI, M, output reg Q);
	parameter GSR = "ENABLED";
`ifdef ECP5_GSR	// functional check: the net of lib/ecp5/gsr_net.v, driven by a GSR block (lib/ecp5/hard_sim.v)
	wire ecp5_gsr_low = GSR == "ENABLED" && ecp5_gsr_net.n === 1'b0;
	always @(ecp5_gsr_low) if (ecp5_gsr_low) force Q = REGSET == "SET"; else release Q;
`endif
	parameter [127:0] CEMUX = "1";
	parameter CLKMUX = "CLK";
	parameter LSRMUX = "LSR";
	parameter SRMODE = "LSR_OVER_CE";
	parameter REGSET = "RESET";
	parameter [127:0] LSRMODE = "LSR";
	wire muxce = CEMUX == "1" ? 1'b1 : CEMUX == "0" ? 1'b0 : CEMUX == "INV" ? ~CE : CE;
	wire muxlsr = LSRMUX == "INV" ? ~LSR : LSR;
	wire muxclk = CLKMUX == "INV" ? ~CLK : CLK;
	wire srval = LSRMODE == "PRLD" ? M : REGSET == "SET";
	initial Q = REGSET == "SET";
	generate
		if (SRMODE == "ASYNC") begin
			always @(posedge muxclk, posedge muxlsr)
				if (muxlsr) Q <= srval;
				else if (muxce && ($time > 0 || DI === 1'b0 || DI === 1'b1)) Q <= DI;
		end else begin
			always @(posedge muxclk)
				if (muxlsr) Q <= srval;
				else if (muxce && ($time > 0 || DI === 1'b0 || DI === 1'b1)) Q <= DI;
		end
	endgenerate
endmodule
`endif

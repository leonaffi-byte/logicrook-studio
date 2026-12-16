// MACHXO_SLICE simulation model (ISC) for netlists decompiled by tools/machxo_vlog.py. One slice of MachXO2 / XO3 / XO3D:
// two LUT4s (MODE LOGIC) or a two-bit carry (MODE CCU2, Yosys' CCU2D), the LUT5/LUT6+ muxes, two flip-flops whose input
// is DI (from the slice's LUTs) for REGn_SD = "1" or M for "0". MODE DPRAM / RAMW: distributed RAM (16x1 per LUT; the
// RAMW slice passes write data and address, straight from A0..D0 and A1..D1, and the LUT address is {D, C, B, A}: MachXO2 as
// nextpnr-machxo2 has it (cells.cc, arch.cc, its commit "ramw and dram changes"), not ECP5's order. Inherited from nextpnr, not
// proven on silicon: this check cannot catch an error in that mapping. Other modes stop the simulation with an error.
// These parts have no tie-off bits on slice inputs, so an unrouted input decides its own value, as nextpnr assumes when it
// leaves a constant unrouted: LUT, carry and M inputs and the clock read 0, CE reads 1 (CEMUX "1" and "CE" are the same
// bits, "0" and "INV" too: the inverter on an unrouted CE gives 0), the reset reads 0 and LSRONMUX "0" turns it off.
// Trellis decodes shared bits to one of the two names, so "0" / "INV" and "1" / "CE" are treated alike.
// Registers: GSR "ENABLED" follows the global reset of MACHXO_GSR. REGMODE LATCH: open while the clock after its mux is low, by Trellis' note
// that a latch has its clock inverted (fuzzers/machxo2/067-ioreg), an assumption for slices.
`timescale 1ns / 1ps
module MACHXO_GLBL;
	reg gsrn = 1'b1;
endmodule

// global set / reset: GSRMODE ACTIVE_LOW; SYNCMODE SYNC samples on the clock
module MACHXO_GSR(input tri1 GSR, input tri0 CLK);
	parameter GSRMODE = "ACTIVE_LOW";
	parameter SYNCMODE = "ASYNC";
	wire act = GSRMODE == "ACTIVE_HIGH" ? ~GSR : GSR;
	generate
		if (SYNCMODE == "SYNC") begin: s
			always @(posedge CLK) MACHXO_GLBL.gsrn <= act;
		end else begin: a
			initial begin	// also when the input stands at its active value from the start, which is no event for always @*
				#0 MACHXO_GLBL.gsrn = act;
				forever @(act) MACHXO_GLBL.gsrn = act;
			end
		end
	endgenerate
endmodule

// one flip-flop or latch; d, clk (after its mux), ce, lsr already resolved
module MACHXO_FF(input d, clk, ce, lsr, output reg q);
	parameter GSR = "ENABLED", SRMODE = "LSR_OVER_CE", REGSET = "SET", REGMODE = "FF";
	localparam V = REGSET == "SET";
	wire g = GSR == "ENABLED" && !MACHXO_GLBL.gsrn;
	initial q = V;
	generate
		if (REGMODE == "LATCH") begin: l
			always @* if (g || lsr) q = V; else if (!clk && ce) q = d;
		end else if (SRMODE == "ASYNC") begin: a
			always @(posedge clk, posedge lsr, posedge g) if (lsr || g) q <= V; else if (ce) q <= d;
		end else begin: s
			always @(posedge clk, posedge g) if (lsr || g) q <= V; else if (ce) q <= d;
		end
	endgenerate
endmodule

module MACHXO_SLICE(
	input tri0 A0, B0, C0, D0, A1, B1, C1, D1, M0, M1, FCI, FXA, FXB, CLK, LSR, DI0, DI1, WD0, WD1,
	input tri0 WAD0, WAD1, WAD2, WAD3, WRE, WCK,
	input tri1 CE,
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
		if (MODE == "LOGIC" || MODE == "NONE") begin: logic_mode
			LUT4 #(.INIT(LUT0_INITVAL)) lut0 (.A(A0), .B(B0), .C(C0), .D(D0), .Z(F0));
			LUT4 #(.INIT(LUT1_INITVAL)) lut1 (.A(A1), .B(B1), .C(C1), .D(D1), .Z(F1));
			assign FCO = 1'bx;
		end else if (MODE == "CCU2") begin: ccu2_mode
			CCU2D #(.INIT0(LUT0_INITVAL), .INIT1(LUT1_INITVAL), .INJECT1_0(CCU2_INJECT1_0), .INJECT1_1(CCU2_INJECT1_1))
				ccu2 (.CIN(FCI), .A0(A0), .B0(B0), .C0(C0), .D0(D0), .A1(A1), .B1(B1), .C1(C1), .D1(D1), .S0(F0), .S1(F1),
				.COUT(FCO));
		end else if (MODE == "DPRAM") begin: dpram_mode	// two 16x1 RAMs, as Yosys' TRELLIS_COMB (nextpnr's model)
			reg [15:0] ram0 = LUT0_INITVAL, ram1 = LUT1_INITVAL;
			wire wck = (WCKMUX == "INV" || WCKMUX == "1") ? ~WCK : WCK;
			wire wre = (WREMUX == "INV" || WREMUX == "1") ? ~WRE : WRE;
			always @(posedge wck)
				if (wre) begin
					ram0[{WAD3, WAD2, WAD1, WAD0}] <= WD0;
					ram1[{WAD3, WAD2, WAD1, WAD0}] <= WD1;
				end
			assign F0 = ram0[{D0, C0, B0, A0}], F1 = ram1[{D1, C1, B1, A1}], FCO = 1'bx;
		end else if (MODE == "RAMW") begin: ramw_mode	// write data and address for the DPRAM slices (nextpnr arch.cc)
			assign {F0, F1, FCO} = 3'bx;
		end else begin: unsupported
			initial $fatal(1, "MACHXO_SLICE %m: MODE %s not modelled", MODE);
		end
	endgenerate
	PFUMX lut5 (.ALUT(F1), .BLUT(F0), .C0(M0), .Z(OFX0));
	L6MUX21 lut6 (.D0(FXA), .D1(FXB), .SD(M1), .Z(OFX1));
	assign {WDO0, WDO1, WDO2, WDO3, WADO0, WADO1, WADO2, WADO3} = MODE == "RAMW" ? {A1, B1, C1, D1, A0, B0, C0, D0} : 8'bx;

	wire clk = (CLKMUX == "INV" || CLKMUX == "1") ? ~CLK : CLK;
	wire ce = (CEMUX == "INV" || CEMUX == "0") ? ~CE : CE;
	wire lsr = LSRONMUX == "0" ? 1'b0 : LSRMUX == "INV" ? ~LSR : LSR;
	MACHXO_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(REG0_REGSET), .REGMODE(REGMODE)) ff0 (.clk(clk), .lsr(lsr), .ce(ce), .d(REG0_SD == "1" ? DI0 : M0), .q(Q0));
	MACHXO_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(REG1_REGSET), .REGMODE(REGMODE)) ff1 (.clk(clk), .lsr(lsr), .ce(ce), .d(REG1_SD == "1" ? DI1 : M1), .q(Q1));
endmodule

// clock buffer on the way into the global network: CE unrouted reads 1
// CE taken on the clock's falling edge (a glitch-free gate; the same model as DCCA, lib/machxo/prims_sim.v)
module MACHXO_DCC(input CLKI, input tri1 CE, output CLKO);
	reg en = 1'b1;
	always @(negedge CLKI) en <= CE;
	assign CLKO = CLKI & en;
endmodule

// The IO register block, settings from the tile: MODE IREG_OREG or IDDR_ODDR. Pins as patches/nextpnr-machxo2: the input register's output and Q0 of a
// DDR input on IP, Q1 on IN (IN reads x in IREG_OREG, so a design wired to it fails); output register's data and D0 of DDR on OPOS, D1 on ONEG; tristate
// register's data on TS. Which pin is which is not known from any open source, see that patch's README: this catches a wrong setting or connection against
// that one assumption. INDD is the pad with the delay taken as zero. An inverter on CE only exists on the left and right sides.
module MACHXO_IOLOGIC(input tri0 PADDI, DI, OPOS, ONEG, TS, CLK, LSR, ECLK, SLIP, TDX0, TDX1, TDX2, TDX3, TDX4, TDX5, TDX6, TDX7, input tri1 CE,
	output IN, IP, INDD, IOLDO, IOLTO, RXD0, RXD1, RXD2, RXD3, RXDA0, RXDA1, RXDA2, RXDA3, RXDA4, RXDA5, RXDA6, RXDA7);
	parameter MODE = "IREG_OREG";
	parameter IDDR4_LVDS71 = "NONE", ODDR4_LVDS71 = "NONE";
	parameter CLKIMUX = "0", CLKOMUX = "0", LSRIMUX = "0", LSROMUX = "0", CEIMUX = "1", CEOMUX = "1", CEMUX = "CE", LSRMUX = "LSR", TSMUX = "TS";
	parameter SRMODE = "ASYNC", GSR = "ENABLED";
	parameter FF_INREGMODE = "FF", FF_REGSET = "RESET", OUTREG_OUTREGMODE = "FF", OUTREG_REGSET = "RESET", TSREG_OUTREGMODE = "FF", TSREG_REGSET = "RESET";
	parameter USED_IN = 0, USED_OUT = 0, USED_TS = 0;
	wire clki = CLKIMUX == "INV" ? ~CLK : CLKIMUX == "CLK" ? CLK : 1'b0;
	wire clko = CLKOMUX == "INV" ? ~CLK : CLKOMUX == "CLK" ? CLK : 1'b0;
	wire lsr0 = LSRMUX == "INV" ? ~LSR : LSR;
	wire lsri = LSRIMUX == "LSRMUX" ? lsr0 : 1'b0, lsro = LSROMUX == "LSRMUX" ? lsr0 : 1'b0;
	wire ce0 = CEMUX == "INV" ? ~CE : CE;
	wire cei = CEIMUX == "CEMUX" ? ce0 : 1'b1, ceo = CEOMUX == "CEMUX" ? ce0 : 1'b1;
	assign INDD = PADDI;
	generate
		if (MODE == "IREG_OREG") begin: reg_mode
			MACHXO_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(FF_REGSET), .REGMODE(FF_INREGMODE)) fi (.clk(clki), .lsr(lsri), .ce(cei), .d(PADDI), .q(IP));
			MACHXO_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(OUTREG_REGSET), .REGMODE(OUTREG_OUTREGMODE)) fo (.clk(clko), .lsr(lsro), .ce(ceo), .d(OPOS), .q(IOLDO));
			MACHXO_FF #(.GSR(GSR), .SRMODE(SRMODE), .REGSET(TSREG_REGSET), .REGMODE(TSREG_OUTREGMODE)) ft (.clk(clko), .lsr(lsro), .ce(ceo), .d(TSMUX == "INV" ? ~TS : TS), .q(IOLTO));
			assign IN = 1'bx;
		end else if (MODE == "IDDR_ODDR") begin: ddr_mode
			IDDRXE #(.GSR(GSR)) di (.D(PADDI), .SCLK(clki), .RST(lsri), .Q0(IP), .Q1(IN));
			ODDRXE #(.GSR(GSR)) d_o (.D0(OPOS), .D1(ONEG), .SCLK(clko), .RST(lsro), .Q(IOLDO));
			assign IOLTO = 1'b0;
		end else if (MODE == "IDDR2") begin: gear2_in	// gearing, lib/machxo/prims_sim.v; input gearing is reset through the output side's mux (the vendor flow sets LSROMUX for it)
			MACHXO_GEARIN #(4) g (.D(PADDI), .ECLK(ECLK), .SCLK(clki), .RST(lsro), .ALIGNWD(SLIP), .Q({RXD3, RXD2, RXD1, RXD0}));
		end else if (MODE == "IDDR4" && IDDR4_LVDS71 == "NO") begin: gear4_in
			MACHXO_GEARIN #(8) g (.D(PADDI), .ECLK(ECLK), .SCLK(clki), .RST(lsro), .ALIGNWD(SLIP), .Q({RXDA7, RXDA6, RXDA5, RXDA4, RXDA3, RXDA2, RXDA1, RXDA0}));
		end else if (MODE == "IDDR4" && IDDR4_LVDS71 == "YES") begin: gear71_in
			MACHXO_GEARIN #(7) g (.D(PADDI), .ECLK(ECLK), .SCLK(clki), .RST(lsro), .ALIGNWD(SLIP), .Q({RXDA6, RXDA5, RXDA4, RXDA3, RXDA2, RXDA1, RXDA0}));
		end else if (MODE == "ODDR2") begin: gear2_out
			MACHXO_GEAROUT #(4) g (.D({TDX3, TDX2, TDX1, TDX0}), .ECLK(ECLK), .SCLK(clko), .RST(lsro), .Q(IOLDO));
			assign IOLTO = 1'b0;
		end else if (MODE == "ODDR4" && ODDR4_LVDS71 == "NO") begin: gear4_out
			MACHXO_GEAROUT #(8) g (.D({TDX7, TDX6, TDX5, TDX4, TDX3, TDX2, TDX1, TDX0}), .ECLK(ECLK), .SCLK(clko), .RST(lsro), .Q(IOLDO));
			assign IOLTO = 1'b0;
		end else if (MODE == "ODDR4" && ODDR4_LVDS71 == "YES") begin: gear71_out
			MACHXO_GEAROUT #(7) g (.D({TDX6, TDX5, TDX4, TDX3, TDX2, TDX1, TDX0}), .ECLK(ECLK), .SCLK(clko), .RST(lsro), .Q(IOLDO));
			assign IOLTO = 1'b0;
		end else begin: unsupported
			initial $fatal(1, "MACHXO_IOLOGIC %m: MODE %s not modelled", MODE);
		end
	endgenerate
endmodule

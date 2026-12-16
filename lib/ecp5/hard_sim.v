// hard_sim.v (ISC): simulation models of the ECP5 blocks Yosys has only as black boxes, for the functional check (scripts/check.sh). Two faces of one behaviour:
//  - the primitives by name (EHXPLLL, IDDRX1F, ...), for the RTL side;
//  - ECP5_HARD_<kind>, the same behaviour from the block's settings in the bitstream, for the decompiled side (tools/ecp_vlog_run.py instantiates them, settings as defparams).
// What backs them: results/ecp5-coverage.md, per block. Nothing here was compared with a chip or with Lattice's models.
//  - Open sources: PLL frequencies and phases (Trellis' ecppll.cpp), OSCG frequency (nextpnr pack.cc), pin lists (Yosys cells_bb.v, Trellis Bels.cpp), which setting belongs to which primitive (nextpnr pack.cc, bitstream.cc).
//  - INFERRED: the order of bits in the gearboxes, reset values, the alignment step, DCSC selection, the clock enable latch. The model is the same on both sides, so these tests show that wiring and settings
//    reach the block through placement, routing and the bitstream; they do not show what a chip does.
//  - STAND-INS, not behaviour: DQSBUFM, DDRDLLA, DLLDELD, DTR, JTAGG, SEDGA, DCUA, EXTREFB, PCSCLKDIV, USRMCLK, and the delay value of DELAYF / DELAYG (no delay in simulation). Outputs: a free-running pseudo-random sequence
//    folded with the inputs; inputs: "HIP" lines in the simulation log, compared by check.sh.
// Generated clocks and registered outputs change 10 to 100 ps after their cause: the decompiled side has more delta cycles on a clock than the RTL, and this makes the order of events the same in both.
`timescale 1ns / 1ps

module ecp5_standin #(parameter NI = 1, NO = 1, parameter [255:0] NAME = "standin") (input [NI-1:0] in, output [NO-1:0] out);
	reg [31:0] st = 32'h9e3779b9;
	reg [NI-1:0] seen = 0;
	reg [NI-1:0] kn;
	integer i;
	reg [31:0] fold;
	always @(*) for (i = 0; i < NI; i = i + 1) kn[i] = in[i] === 1'b1;
	initial begin
		#0.001;
		forever begin
			#7.3;
			fold = 0;
			for (i = 0; i < NI; i = i + 1) if (kn[i]) fold = fold ^ (32'h2f0b4a87 * (2 * i + 1));
			st = {st[30:0], st[31] ^ st[21] ^ st[1] ^ st[0]} ^ fold;
			if (kn !== seen) begin seen = kn; $display("HIP %0s %b", NAME, seen); end
		end
	end
	genvar k;
	generate for (k = 0; k < NO; k = k + 1) begin : g
		assign out[k] = st[(k * 7 + 3) % 32];
	end endgenerate
endmodule

// -------- clocks

module ecp5_dcc_core(input CLKI, CE, output CLKO);
	reg en = 0;
	always @(*) if (!CLKI) en = CE !== 1'b0;
	assign #0.01 CLKO = CLKI & en;	// the enable is latched while the clock is low (inferred)
endmodule

module DCCA(input CLKI, CE, output CLKO);
	ecp5_dcc_core u (.CLKI(CLKI), .CE(CE), .CLKO(CLKO));
endmodule

module ECP5_HARD_DCC(input CLKI, CE, output CLKO);
	ecp5_dcc_core u (.CLKI(CLKI), .CE(CE), .CLKO(CLKO));
endmodule

module ecp5_dcs_core(input CLK0, CLK1, SEL0, SEL1, MODESEL, output DCSOUT);
	parameter DCSMODE = "POS";
	// inferred: SEL0 selects with MODESEL low, SEL1 with MODESEL high; the glitch-free switching and the idle levels of the other modes are not modelled, only CLK0 / CLK1
	wire sel = MODESEL === 1'b1 ? SEL1 === 1'b1 : SEL0 === 1'b1;
	assign #0.01 DCSOUT = DCSMODE == "CLK0" ? CLK0 : DCSMODE == "CLK1" ? CLK1 : sel ? CLK1 : CLK0;
endmodule

module DCSC(input CLK0, CLK1, SEL0, SEL1, MODESEL, output DCSOUT);
	parameter DCSMODE = "POS";
	ecp5_dcs_core #(.DCSMODE(DCSMODE)) u (CLK0, CLK1, SEL0, SEL1, MODESEL, DCSOUT);
endmodule

module ECP5_HARD_DCS(input CLK0, CLK1, SEL0, SEL1, MODESEL, output DCSOUT);
	parameter DCSMODE = "POS";
	ecp5_dcs_core #(.DCSMODE(DCSMODE)) u (CLK0, CLK1, SEL0, SEL1, MODESEL, DCSOUT);
endmodule

module ECLKSYNCB(input ECLKI, STOP, output ECLKO);
	assign #0.01 ECLKO = ECLKI & (STOP !== 1'b1);
endmodule

module ECP5_HARD_ECLKSYNC(input ECLKI, STOP, output ECLKO);
	assign #0.01 ECLKO = ECLKI & (STOP !== 1'b1);
endmodule

// the edge clock tree: no function, in the routed design only
module ECP5_HARD_ECLKBUF(input ECLKI, output ECLKO);
	assign ECLKO = ECLKI;
endmodule

module ECLKBRIDGECS(input CLK0, CLK1, SEL, output ECSOUT);
	assign #0.01 ECSOUT = SEL === 1'b1 ? CLK1 : CLK0;
endmodule

module ECP5_HARD_ECLKBRIDGE(input CLK0, CLK1, SEL, output ECSOUT);
	assign #0.01 ECSOUT = SEL === 1'b1 ? CLK1 : CLK0;
endmodule

// DIV: 2.0 (2 periods of CLKI to one of CDIVX), 3.5, 4.0, 5.0: counted in edges of CLKI. ALIGNWD takes one edge out (inferred). RST holds it low.
module ecp5_clkdiv_core(input CLKI, RST, ALIGNWD, output reg CDIVX);
	parameter real EDGES = 4;
	integer n = 0;
	initial CDIVX = 0;
	reg al = 0;
	always @(posedge ALIGNWD) al <= 1;
	always @(posedge CLKI or negedge CLKI or posedge RST)
		if (RST === 1'b1) begin n = 0; CDIVX <= #0.02 0; end
		else if (CLKI === 1'b1 || CLKI === 1'b0) begin
			if (al) al <= 0;
			else begin
				n = n + 1;
				if (n >= EDGES) n = 0;
				CDIVX <= #0.02 n < EDGES / 2;
			end
		end
endmodule

module CLKDIVF(input CLKI, RST, ALIGNWD, output CDIVX);
	parameter GSR = "DISABLED";
	parameter DIV = "2.0";
	ecp5_clkdiv_core #(.EDGES(DIV == "3.5" ? 7 : DIV == "4.0" ? 8 : DIV == "5.0" ? 10 : 4)) u (CLKI, RST, ALIGNWD, CDIVX);
endmodule

module ECP5_HARD_CLKDIV(input CLKI, RST, ALIGNWD, output CDIVX);
	parameter DIV = "2.0";
	parameter GSR = "DISABLED";
	ecp5_clkdiv_core #(.EDGES(DIV == "3.5" ? 7 : DIV == "4.0" ? 8 : DIV == "5.0" ? 10 : 4)) u (CLKI, RST, ALIGNWD, CDIVX);
endmodule

// one PLL output: free running from the moment the reference period is known, with its phase
module ecp5_pll_out(input go, input real half, input real phase, input en, output reg o);
	initial o = 0;
	reg run = 0;
	always @(posedge go) begin
		#(phase);
		forever begin
			o = en;
			#(half);
			o = 0;
			#(half);
		end
	end
endmodule

module ecp5_pll_core(input CLKI, CLKFB, RST, STDBY, ENOP, ENOS, ENOS2, ENOS3, output CLKOP, CLKOS, CLKOS2, CLKOS3, LOCK);
	parameter integer CLKI_DIV = 1, CLKFB_DIV = 1, CLKOP_DIV = 8, CLKOS_DIV = 8, CLKOS2_DIV = 8, CLKOS3_DIV = 8;
	parameter integer CLKOP_CPHASE = 0, CLKOS_CPHASE = 0, CLKOS2_CPHASE = 0, CLKOS3_CPHASE = 0, CLKOP_FPHASE = 0, CLKOS_FPHASE = 0, CLKOS2_FPHASE = 0, CLKOS3_FPHASE = 0;
	parameter CLKOP_ENABLE = "ENABLED", CLKOS_ENABLE = "ENABLED", CLKOS2_ENABLE = "ENABLED", CLKOS3_ENABLE = "ENABLED";
	parameter FEEDBK_PATH = "CLKOP";
	parameter OUTDIVIDER_MUXA = "DIVA", OUTDIVIDER_MUXB = "DIVB", OUTDIVIDER_MUXC = "DIVC", OUTDIVIDER_MUXD = "DIVD";
	parameter PLLRST_ENA = "DISABLED";
	real t0 = 0, per = 0, vco = 0;
	integer seen = 0, lock_n = 0;
	reg go = 0;
	wire rst = PLLRST_ENA == "ENABLED" && RST === 1'b1;
	// fout = fvco / DIV, fvco = fin / CLKI_DIV * CLKFB_DIV * (the divider of the feedback output): Trellis' ecppll.cpp
	integer fbdiv;
	initial fbdiv = FEEDBK_PATH == "CLKOS" || FEEDBK_PATH == "INT_OS" ? CLKOS_DIV : FEEDBK_PATH == "CLKOS2" || FEEDBK_PATH == "INT_OS2" ? CLKOS2_DIV : FEEDBK_PATH == "CLKOS3" || FEEDBK_PATH == "INT_OS3" ? CLKOS3_DIV : CLKOP_DIV;
	real hop = 1, hos = 1, hos2 = 1, hos3 = 1, pop = 0, pos = 0, pos2 = 0, pos3 = 0;
	always @(posedge CLKI) begin
		if (seen == 1) begin
			per = $realtime - t0;
			vco = per * CLKI_DIV / (CLKFB_DIV * fbdiv);
			hop = vco * CLKOP_DIV / 2; hos = vco * CLKOS_DIV / 2; hos2 = vco * CLKOS2_DIV / 2; hos3 = vco * CLKOS3_DIV / 2;
			pop = vco * (CLKOP_CPHASE + CLKOP_FPHASE / 8.0) + 0.1; pos = vco * (CLKOS_CPHASE + CLKOS_FPHASE / 8.0) + 0.1; pos2 = vco * (CLKOS2_CPHASE + CLKOS2_FPHASE / 8.0) + 0.1; pos3 = vco * (CLKOS3_CPHASE + CLKOS3_FPHASE / 8.0) + 0.1;
			go <= 1;
		end
		t0 = $realtime;
		seen = seen + 1;
	end
	always @(posedge CLKI or posedge rst) if (rst) lock_n <= 0; else if (lock_n < 16) lock_n <= lock_n + 1;
	assign #0.1 LOCK = lock_n >= 16;
	wire op, os, os2, os3;
	ecp5_pll_out a (go, hop, pop, CLKOP_ENABLE == "ENABLED" && !rst, op);
	ecp5_pll_out b (go, hos, pos, CLKOS_ENABLE == "ENABLED" && !rst, os);
	ecp5_pll_out c (go, hos2, pos2, CLKOS2_ENABLE == "ENABLED" && !rst, os2);
	ecp5_pll_out d (go, hos3, pos3, CLKOS3_ENABLE == "ENABLED" && !rst, os3);
	assign CLKOP = OUTDIVIDER_MUXA == "REFCLK" ? CLKI : op;
	assign CLKOS = OUTDIVIDER_MUXB == "REFCLK" ? CLKI : os;
	assign CLKOS2 = OUTDIVIDER_MUXC == "REFCLK" ? CLKI : os2;
	assign CLKOS3 = OUTDIVIDER_MUXD == "REFCLK" ? CLKI : os3;
endmodule

module EHXPLLL(input CLKI, CLKFB, PHASESEL1, PHASESEL0, PHASEDIR, PHASESTEP, PHASELOADREG, STDBY, PLLWAKESYNC, RST, ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, output CLKOP, CLKOS, CLKOS2, CLKOS3, LOCK, INTLOCK, REFCLK, CLKINTFB);
	parameter integer CLKI_DIV = 1, CLKFB_DIV = 1, CLKOP_DIV = 8, CLKOS_DIV = 8, CLKOS2_DIV = 8, CLKOS3_DIV = 8;
	parameter CLKOP_ENABLE = "ENABLED", CLKOS_ENABLE = "ENABLED", CLKOS2_ENABLE = "ENABLED", CLKOS3_ENABLE = "ENABLED";
	parameter integer CLKOP_CPHASE = 0, CLKOS_CPHASE = 0, CLKOS2_CPHASE = 0, CLKOS3_CPHASE = 0, CLKOP_FPHASE = 0, CLKOS_FPHASE = 0, CLKOS2_FPHASE = 0, CLKOS3_FPHASE = 0;
	parameter FEEDBK_PATH = "CLKOP", CLKOP_TRIM_POL = "RISING", CLKOS_TRIM_POL = "RISING", OUTDIVIDER_MUXA = "DIVA", OUTDIVIDER_MUXB = "DIVB", OUTDIVIDER_MUXC = "DIVC", OUTDIVIDER_MUXD = "DIVD";
	parameter integer CLKOP_TRIM_DELAY = 0, CLKOS_TRIM_DELAY = 0;
	parameter STDBY_ENABLE = "DISABLED", DPHASE_SOURCE = "DISABLED", PLLRST_ENA = "DISABLED", INTFB_WAKE = "DISABLED";
	ecp5_pll_core #(.CLKI_DIV(CLKI_DIV), .CLKFB_DIV(CLKFB_DIV), .CLKOP_DIV(CLKOP_DIV), .CLKOS_DIV(CLKOS_DIV), .CLKOS2_DIV(CLKOS2_DIV), .CLKOS3_DIV(CLKOS3_DIV), .CLKOP_CPHASE(CLKOP_CPHASE), .CLKOS_CPHASE(CLKOS_CPHASE), .CLKOS2_CPHASE(CLKOS2_CPHASE), .CLKOS3_CPHASE(CLKOS3_CPHASE), .CLKOP_FPHASE(CLKOP_FPHASE), .CLKOS_FPHASE(CLKOS_FPHASE), .CLKOS2_FPHASE(CLKOS2_FPHASE), .CLKOS3_FPHASE(CLKOS3_FPHASE), .CLKOP_ENABLE(CLKOP_ENABLE), .CLKOS_ENABLE(CLKOS_ENABLE), .CLKOS2_ENABLE(CLKOS2_ENABLE), .CLKOS3_ENABLE(CLKOS3_ENABLE), .FEEDBK_PATH(FEEDBK_PATH), .OUTDIVIDER_MUXA(OUTDIVIDER_MUXA), .OUTDIVIDER_MUXB(OUTDIVIDER_MUXB), .OUTDIVIDER_MUXC(OUTDIVIDER_MUXC), .OUTDIVIDER_MUXD(OUTDIVIDER_MUXD), .PLLRST_ENA(PLLRST_ENA))
		u (CLKI, CLKFB, RST, STDBY, ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, CLKOP, CLKOS, CLKOS2, CLKOS3, LOCK);
	assign INTLOCK = LOCK;
	assign REFCLK = CLKI;
	assign CLKINTFB = CLKOP;
endmodule

module ECP5_HARD_PLL(input CLKI, CLKFB, PHASESEL1, PHASESEL0, PHASEDIR, PHASESTEP, PHASELOADREG, STDBY, PLLWAKESYNC, RST, ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, REFCLK, output CLKOP, CLKOS, CLKOS2, CLKOS3, LOCK, INTLOCK, CLKINTFB);
	parameter integer CLKI_DIV = 1, CLKFB_DIV = 1, CLKOP_DIV = 8, CLKOS_DIV = 8, CLKOS2_DIV = 8, CLKOS3_DIV = 8;
	parameter integer CLKOP_CPHASE = 0, CLKOS_CPHASE = 0, CLKOS2_CPHASE = 0, CLKOS3_CPHASE = 0, CLKOP_FPHASE = 0, CLKOS_FPHASE = 0, CLKOS2_FPHASE = 0, CLKOS3_FPHASE = 0;
	parameter CLKOP_ENABLE = "ENABLED", CLKOS_ENABLE = "ENABLED", CLKOS2_ENABLE = "ENABLED", CLKOS3_ENABLE = "ENABLED";
	parameter FEEDBK_PATH = "CLKOP", OUTDIVIDER_MUXA = "DIVA", OUTDIVIDER_MUXB = "DIVB", OUTDIVIDER_MUXC = "DIVC", OUTDIVIDER_MUXD = "DIVD", PLLRST_ENA = "DISABLED";
	ecp5_pll_core #(.CLKI_DIV(CLKI_DIV), .CLKFB_DIV(CLKFB_DIV), .CLKOP_DIV(CLKOP_DIV), .CLKOS_DIV(CLKOS_DIV), .CLKOS2_DIV(CLKOS2_DIV), .CLKOS3_DIV(CLKOS3_DIV), .CLKOP_CPHASE(CLKOP_CPHASE), .CLKOS_CPHASE(CLKOS_CPHASE), .CLKOS2_CPHASE(CLKOS2_CPHASE), .CLKOS3_CPHASE(CLKOS3_CPHASE), .CLKOP_FPHASE(CLKOP_FPHASE), .CLKOS_FPHASE(CLKOS_FPHASE), .CLKOS2_FPHASE(CLKOS2_FPHASE), .CLKOS3_FPHASE(CLKOS3_FPHASE), .CLKOP_ENABLE(CLKOP_ENABLE), .CLKOS_ENABLE(CLKOS_ENABLE), .CLKOS2_ENABLE(CLKOS2_ENABLE), .CLKOS3_ENABLE(CLKOS3_ENABLE), .FEEDBK_PATH(FEEDBK_PATH), .OUTDIVIDER_MUXA(OUTDIVIDER_MUXA), .OUTDIVIDER_MUXB(OUTDIVIDER_MUXB), .OUTDIVIDER_MUXC(OUTDIVIDER_MUXC), .OUTDIVIDER_MUXD(OUTDIVIDER_MUXD), .PLLRST_ENA(PLLRST_ENA))
		u (CLKI, CLKFB, RST, STDBY, ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, CLKOP, CLKOS, CLKOS2, CLKOS3, LOCK);
	assign INTLOCK = LOCK;
	assign CLKINTFB = CLKOP;
endmodule

module ecp5_osc_core(output reg OSC);
	parameter integer DIV = 128;
	initial begin
		OSC = 0;
		#0.003;
		forever #(1000.0 * DIV / 310.0 / 2) OSC = ~OSC;	// 310 MHz / DIV: nextpnr's constraint (pack.cc)
	end
endmodule

module OSCG(output OSC);
	parameter integer DIV = 128;
	ecp5_osc_core #(.DIV(DIV)) u (OSC);
endmodule

module ECP5_HARD_OSC(output OSC, SEDSTDBY);
	parameter integer DIV = 128;	// the bitstream cannot tell 128 from 127: nextpnr writes 127 for both (bitstream.cc)
	ecp5_osc_core #(.DIV(DIV == 127 ? 128 : DIV)) u (OSC);
	assign SEDSTDBY = 0;
endmodule

// -------- global set and reset

// One net per simulation, active low, in lib/ecp5/gsr_net.v: flip-flops with GSR enabled watch it (lib/ecp5/trellis_slice_sim.v's ecp5_slice_ff, and the copy of Yosys' TRELLIS_FF that check.sh makes). No GSR cell: stays high.
module GSR(input GSR);
	always @(*) ecp5_gsr_net.n = GSR;
endmodule

module SGSR(input GSR, CLK);
	always @(posedge CLK) ecp5_gsr_net.n <= #0.05 GSR;
endmodule

module ECP5_HARD_GSR(input GSR, CLK);
	parameter GSRMODE = "ACTIVE_LOW";
	parameter SYNCMODE = "ASYNC";
	wire g = GSRMODE == "ACTIVE_HIGH" ? ~GSR : GSR;
	generate
		if (SYNCMODE == "SYNC") always @(posedge CLK) ecp5_gsr_net.n <= #0.05 g;
		else always @(*) ecp5_gsr_net.n = g;
	endgenerate
endmodule

module PUR(input PUR);
	parameter RST_PULSE = 1;
endmodule

// -------- stand-ins

module DTR(input STARTPULSE, output DTROUT7, DTROUT6, DTROUT5, DTROUT4, DTROUT3, DTROUT2, DTROUT1, DTROUT0);
	ecp5_standin #(1, 8, "DTR") s (STARTPULSE, {DTROUT7, DTROUT6, DTROUT5, DTROUT4, DTROUT3, DTROUT2, DTROUT1, DTROUT0});
endmodule

module ECP5_HARD_DTR(input STARTPULSE, output DTROUT7, DTROUT6, DTROUT5, DTROUT4, DTROUT3, DTROUT2, DTROUT1, DTROUT0);
	ecp5_standin #(1, 8, "DTR") s (STARTPULSE, {DTROUT7, DTROUT6, DTROUT5, DTROUT4, DTROUT3, DTROUT2, DTROUT1, DTROUT0});
endmodule

module JTAGG(input TCK, TMS, TDI, JTDO2, JTDO1, output TDO, JTDI, JTCK, JRTI2, JRTI1, JSHIFT, JUPDATE, JRSTN, JCE2, JCE1);
	parameter ER1 = "ENABLED", ER2 = "ENABLED";
	wire tdo;
	ecp5_standin #(2, 9, "JTAGG") s ({JTDO2, JTDO1}, {JTDI, JTCK, JRTI2, JRTI1, JSHIFT, JUPDATE, JRSTN, JCE2, JCE1});
	assign TDO = 0;
endmodule

module ECP5_HARD_JTAGG(input TCK, TMS, TDI, JTDO2, JTDO1, output TDO, JTDI, JTCK, JRTI2, JRTI1, JSHIFT, JUPDATE, JRSTN, JCE2, JCE1);
	parameter ER1 = "ENABLED", ER2 = "ENABLED";
	ecp5_standin #(2, 9, "JTAGG") s ({JTDO2, JTDO1}, {JTDI, JTCK, JRTI2, JRTI1, JSHIFT, JUPDATE, JRSTN, JCE2, JCE1});
	assign TDO = 0;
endmodule

module USRMCLK(input USRMCLKI, USRMCLKTS, output USRMCLKO);
	ecp5_standin #(2, 1, "USRMCLK") s ({USRMCLKTS, USRMCLKI}, USRMCLKO);
endmodule

module ECP5_HARD_USRMCLK(input PADDO, PADDT, output PADDI);
	ecp5_standin #(2, 1, "USRMCLK") s ({PADDT, PADDO}, PADDI);
endmodule

module SEDGA(input SEDENABLE, SEDSTART, SEDFRCERR, output SEDDONE, SEDINPROG, SEDERR);
	parameter SED_CLK_FREQ = "2.4", CHECKALWAYS = "DISABLED";
	ecp5_standin #(3, 3, "SEDGA") s ({SEDFRCERR, SEDSTART, SEDENABLE}, {SEDERR, SEDINPROG, SEDDONE});
endmodule

module ECP5_HARD_SEDGA(input SEDENABLE, SEDSTART, SEDFRCERR, SEDSTDBY, output SEDDONE, SEDINPROG, SEDERR);
	ecp5_standin #(3, 3, "SEDGA") s ({SEDFRCERR, SEDSTART, SEDENABLE}, {SEDERR, SEDINPROG, SEDDONE});
endmodule

module DDRDLLA(input CLK, RST, UDDCNTLN, FREEZE, output DDRDEL, LOCK, DCNTL7, DCNTL6, DCNTL5, DCNTL4, DCNTL3, DCNTL2, DCNTL1, DCNTL0);
	parameter FORCE_MAX_DELAY = "NO", GSR = "ENABLED";
	ecp5_standin #(3, 10, "DDRDLL") s ({FREEZE, UDDCNTLN, RST}, {DDRDEL, LOCK, DCNTL7, DCNTL6, DCNTL5, DCNTL4, DCNTL3, DCNTL2, DCNTL1, DCNTL0});
endmodule

module ECP5_HARD_DDRDLL(input CLK, RST, UDDCNTLN, FREEZE, output DDRDEL, LOCK, DIVOSC, DCNTL7, DCNTL6, DCNTL5, DCNTL4, DCNTL3, DCNTL2, DCNTL1, DCNTL0);
	ecp5_standin #(3, 10, "DDRDLL") s ({FREEZE, UDDCNTLN, RST}, {DDRDEL, LOCK, DCNTL7, DCNTL6, DCNTL5, DCNTL4, DCNTL3, DCNTL2, DCNTL1, DCNTL0});
	assign DIVOSC = 0;
endmodule

module DLLDELD(input A, DDRDEL, LOADN, MOVE, DIRECTION, output Z, CFLAG);
	parameter DEL_ADJ = "PLUS";
	parameter DEL_VAL = 0;
	ecp5_standin #(4, 1, "DLLDEL") s ({DIRECTION, MOVE, LOADN, DDRDEL}, CFLAG);
	assign #0.01 Z = A;
endmodule

module ECP5_HARD_DLLDEL(input A, DDRDEL, LOADN, MOVE, DIRECTION, output Z, CFLAG);
	ecp5_standin #(4, 1, "DLLDEL") s ({DIRECTION, MOVE, LOADN, DDRDEL}, CFLAG);
	assign #0.01 Z = A;
endmodule

// the read and write pointers of DQSBUFM: stand-ins too, an IDDRX2DQA does not use them in this model
module DQSBUFM(input DQSI, READ1, READ0, READCLKSEL2, READCLKSEL1, READCLKSEL0, DDRDEL, ECLK, SCLK, RST, DYNDELAY7, DYNDELAY6, DYNDELAY5, DYNDELAY4, DYNDELAY3, DYNDELAY2, DYNDELAY1, DYNDELAY0, PAUSE, RDLOADN, RDMOVE, RDDIRECTION, WRLOADN, WRMOVE, WRDIRECTION,
		output DQSR90, DQSW, DQSW270, RDPNTR2, RDPNTR1, RDPNTR0, WRPNTR2, WRPNTR1, WRPNTR0, DATAVALID, BURSTDET, RDCFLAG, WRCFLAG);
	parameter DQS_LI_DEL_ADJ = "FACTORYONLY", DQS_LO_DEL_ADJ = "FACTORYONLY", GSR = "ENABLED";
	parameter DQS_LI_DEL_VAL = 0, DQS_LO_DEL_VAL = 0;
	ecp5_standin #(22, 4, "DQSBUF") s ({DQSI, READ1, READ0, READCLKSEL2, READCLKSEL1, READCLKSEL0, RST, DYNDELAY7, DYNDELAY6, DYNDELAY5, DYNDELAY4, DYNDELAY3, DYNDELAY2, DYNDELAY1, DYNDELAY0, PAUSE, RDLOADN, RDMOVE, RDDIRECTION, WRLOADN, WRMOVE, WRDIRECTION}, {DATAVALID, BURSTDET, RDCFLAG, WRCFLAG});
	assign DQSR90 = DQSI, DQSW = ECLK, DQSW270 = ECLK, RDPNTR2 = 0, RDPNTR1 = 0, RDPNTR0 = 0, WRPNTR2 = 0, WRPNTR1 = 0, WRPNTR0 = 0;
endmodule

module ECP5_HARD_DQSBUF(input DQSI, READ1, READ0, READCLKSEL2, READCLKSEL1, READCLKSEL0, DDRDEL, ECLK, SCLK, RST, DYNDELAY7, DYNDELAY6, DYNDELAY5, DYNDELAY4, DYNDELAY3, DYNDELAY2, DYNDELAY1, DYNDELAY0, PAUSE, RDLOADN, RDMOVE, RDDIRECTION, WRLOADN, WRMOVE, WRDIRECTION,
		output DQSR90, DQSW, DQSW270, RDPNTR2, RDPNTR1, RDPNTR0, WRPNTR2, WRPNTR1, WRPNTR0, DATAVALID, BURSTDET, RDCFLAG, WRCFLAG);
	ecp5_standin #(22, 4, "DQSBUF") s ({DQSI, READ1, READ0, READCLKSEL2, READCLKSEL1, READCLKSEL0, RST, DYNDELAY7, DYNDELAY6, DYNDELAY5, DYNDELAY4, DYNDELAY3, DYNDELAY2, DYNDELAY1, DYNDELAY0, PAUSE, RDLOADN, RDMOVE, RDDIRECTION, WRLOADN, WRMOVE, WRDIRECTION}, {DATAVALID, BURSTDET, RDCFLAG, WRCFLAG});
	assign DQSR90 = DQSI, DQSW = ECLK, DQSW270 = ECLK, RDPNTR2 = 0, RDPNTR1 = 0, RDPNTR0 = 0, WRPNTR2 = 0, WRPNTR1 = 0, WRPNTR0 = 0;
endmodule

module EXTREFB(input REFCLKP, REFCLKN, output REFCLKO);
	parameter REFCK_PWDNB = "0b0", REFCK_RTERM = "0b0", REFCK_DCBIAS_EN = "0b0";
	assign #0.01 REFCLKO = REFCLKP;
endmodule

module ECP5_HARD_EXTREF(input REFCLKP, REFCLKN, output REFCLKO);
	assign #0.01 REFCLKO = REFCLKP;
endmodule

module PCSCLKDIV(input CLKI, RST, SEL2, SEL1, SEL0, output CDIV1, CDIVX);
	parameter GSR = "DISABLED";
	assign #0.01 CDIV1 = CLKI;
	ecp5_clkdiv_core #(.EDGES(4)) u (CLKI, RST, 1'b0, CDIVX);
endmodule

module ECP5_HARD_PCSCLKDIV(input CLKI, RST, SEL2, SEL1, SEL0, output CDIV1, CDIVX);
	assign #0.01 CDIV1 = CLKI;
	ecp5_clkdiv_core #(.EDGES(4)) u (CLKI, RST, 1'b0, CDIVX);
endmodule

// -------- I/O gearboxes: one core per kind, both sides. Inferred order: the earliest bit is Q0 / D0.

module ecp5_iddrx1_core(input D, SCLK, RST, output reg Q0, Q1);
	reg p = 0, n = 0;
	initial begin Q0 = 0; Q1 = 0; end
	always @(negedge SCLK or posedge RST) if (RST === 1'b1) n <= 0; else n <= D;
	always @(posedge SCLK or posedge RST)
		if (RST === 1'b1) begin p <= 0; Q0 <= #0.1 0; Q1 <= #0.1 0; end
		else begin p <= D; Q0 <= #0.1 p; Q1 <= #0.1 n; end
endmodule

module ecp5_oddrx1_core(input D0, D1, SCLK, RST, output Q);
	reg r0 = 0, r1 = 0;
	always @(posedge SCLK or posedge RST) if (RST === 1'b1) begin r0 <= 0; r1 <= 0; end else begin r0 <= D0; r1 <= D1; end
	assign #0.1 Q = SCLK ? r0 : r1;
endmodule

// N bits, one per edge of ECLK; the word moves at the rising edge of SCLK. ALIGNWD takes one edge out (inferred)
module ecp5_iddrn_core #(parameter N = 4) (input D, ECLK, SCLK, RST, ALIGNWD, output reg [N-1:0] Q);
	reg [N-1:0] sh = 0;
	reg al = 0;
	initial Q = 0;
	always @(posedge ALIGNWD) al <= 1;
	always @(posedge ECLK or negedge ECLK)
		if (al) al <= 0;
		else sh <= {D, sh[N-1:1]};
	always @(posedge SCLK or posedge RST) if (RST === 1'b1) Q <= #0.1 0; else Q <= #0.1 sh;
endmodule

module ecp5_oddrn_core #(parameter N = 4) (input [N-1:0] D, input ECLK, SCLK, RST, output Q);
	reg [N-1:0] hold = 0, sh = 0;
	reg req = 0, ack = 0;
	always @(posedge SCLK or posedge RST) if (RST === 1'b1) hold <= 0; else begin hold <= D; req <= #0.05 ~req; end
	always @(posedge ECLK or negedge ECLK) if (req != ack) begin sh <= hold; ack <= req; end else sh <= sh >> 1;
	assign #0.1 Q = sh[0];
endmodule

module IDDRX1F(input D, SCLK, RST, output Q0, Q1);
	parameter GSR = "ENABLED";
	ecp5_iddrx1_core u (D, SCLK, RST, Q0, Q1);
endmodule

module ODDRX1F(input SCLK, RST, D0, D1, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrx1_core u (D0, D1, SCLK, RST, Q);
endmodule

module IDDRX2F(input D, SCLK, ECLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3);
	parameter GSR = "ENABLED";
	ecp5_iddrn_core #(4) u (D, ECLK, SCLK, RST, ALIGNWD, {Q3, Q2, Q1, Q0});
endmodule

module IDDR71B(input D, SCLK, ECLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3, Q4, Q5, Q6);
	parameter GSR = "ENABLED";
	ecp5_iddrn_core #(7) u (D, ECLK, SCLK, RST, ALIGNWD, {Q6, Q5, Q4, Q3, Q2, Q1, Q0});
endmodule

module ODDRX2F(input SCLK, ECLK, RST, D0, D1, D2, D3, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrn_core #(4) u ({D3, D2, D1, D0}, ECLK, SCLK, RST, Q);
endmodule

module ODDR71B(input SCLK, ECLK, RST, D0, D1, D2, D3, D4, D5, D6, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrn_core #(7) u ({D6, D5, D4, D3, D2, D1, D0}, ECLK, SCLK, RST, Q);
endmodule

module OSHX2A(input D0, D1, RST, ECLK, SCLK, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrn_core #(4) u ({D1, D1, D0, D0}, ECLK, SCLK, RST, Q);
endmodule

module IDDRX2DQA(input D, DQSR90, ECLK, SCLK, RST, RDPNTR2, RDPNTR1, RDPNTR0, WRPNTR2, WRPNTR1, WRPNTR0, output Q0, Q1, Q2, Q3, QWL);
	parameter GSR = "ENABLED";
	ecp5_iddrn_core #(4) u (D, ECLK, SCLK, RST, 1'b0, {Q3, Q2, Q1, Q0});
	assign QWL = Q0;
endmodule

module ODDRX2DQA(input D0, D1, D2, D3, RST, ECLK, SCLK, DQSW270, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrn_core #(4) u ({D3, D2, D1, D0}, ECLK, SCLK, RST, Q);
endmodule

module ODDRX2DQSB(input D0, D1, D2, D3, RST, ECLK, SCLK, DQSW, output Q);
	parameter GSR = "ENABLED";
	ecp5_oddrn_core #(4) u ({D3, D2, D1, D0}, ECLK, SCLK, RST, Q);
endmodule

module TSHX2DQA(input T0, T1, SCLK, ECLK, DQSW270, RST, output Q);
	parameter GSR = "ENABLED", REGSET = "SET";
	ecp5_oddrn_core #(4) u ({T1, T1, T0, T0}, ECLK, SCLK, RST, Q);
endmodule

module TSHX2DQSA(input T0, T1, SCLK, ECLK, DQSW, RST, output Q);
	parameter GSR = "ENABLED", REGSET = "SET";
	ecp5_oddrn_core #(4) u ({T1, T1, T0, T0}, ECLK, SCLK, RST, Q);
endmodule

// no delay in simulation; the delay value is compared by the formal check
module DELAYG(input A, output Z);
	parameter DEL_MODE = "USER_DEFINED";
	parameter DEL_VALUE = 0;
	assign #0.01 Z = A;
endmodule

module DELAYF(input A, LOADN, MOVE, DIRECTION, output Z, CFLAG);
	parameter DEL_MODE = "USER_DEFINED";
	parameter DEL_VALUE = 0;
	assign #0.01 Z = A;
	ecp5_standin #(3, 1, "DELAY") s ({DIRECTION, MOVE, LOADN}, CFLAG);
endmodule

// one I/O cell as the bitstream sets it. PADDI, DI: from the pad. IOLDO, IOLTO: to the pad. Registers: FF.INREGMODE, OUTREG.OUTREGMODE, TSREG.OUTREGMODE with their muxes.
module ECP5_HARD_IOLOGIC(input PADDI, DI, CLK, CE, LSR, ECLK, LOADN, MOVE, DIRECTION, SLIP, TSDATA0, TSDATA1, TXDATA0, TXDATA1, TXDATA2, TXDATA3, TXDATA4, TXDATA5, TXDATA6, DQSR90, DQSW, DQSW270, RDPNTR0, RDPNTR1, RDPNTR2, WRPNTR0, WRPNTR1, WRPNTR2, IOLDOI,
		output IOLDO, IOLDOD, IOLTO, INDD, INFF, RXDATA0, RXDATA1, RXDATA2, RXDATA3, RXDATA4, RXDATA5, RXDATA6, CFLAG);
	parameter MODE = "NONE", IDDRXN_MODE = "NONE", ODDRXN_MODE = "NONE", MIDDRX_MODE = "NONE", MODDRX_MODE = "NONE", MTDDRX_MODE = "NONE", MTDDRX_REGSET = "RESET";
	parameter FF_INREGMODE = "NONE", FF_REGSET = "RESET", OUTREG_OUTREGMODE = "NONE", OUTREG_REGSET = "RESET", TSREG_OUTREGMODE = "NONE", TSREG_REGSET = "RESET";
	parameter CLKIMUX = "CLK", CLKOMUX = "CLK", LSRIMUX = "0", LSROMUX = "0", LSRMUX = "LSR", CEIMUX = "1", CEOMUX = "1", CEMUX = "CE", SRMODE = "ASYNC", IOLTOMUX = "NONE", DELAY_OUTDEL = "DISABLED";
	wire iclk = CLKIMUX == "INV" ? ~CLK : CLKIMUX == "0" ? 1'b0 : CLK;
	wire oclk = CLKOMUX == "INV" ? ~CLK : CLKOMUX == "0" ? 1'b0 : CLK;
	wire lsr = (LSRMUX == "INV" ? ~LSR : LSR) === 1'b1;
	wire ilsr = LSRIMUX != "0" && lsr;
	wire olsr = LSROMUX != "0" && lsr;
	wire ce = CEMUX == "INV" ? ~CE : CE;
	wire ice = CEIMUX == "1" || ce === 1'b1;
	wire oce = CEOMUX == "1" || ce === 1'b1;
	// registers
	reg inff = FF_REGSET == "SET", oreg = OUTREG_REGSET == "SET", treg = TSREG_REGSET == "SET";
	generate
		if (SRMODE == "ASYNC") begin
			always @(posedge iclk or posedge ilsr) if (ilsr) inff <= FF_REGSET == "SET"; else if (ice) inff <= PADDI;
			always @(posedge oclk or posedge olsr) if (olsr) oreg <= OUTREG_REGSET == "SET"; else if (oce) oreg <= TXDATA0;
			always @(posedge oclk or posedge olsr) if (olsr) treg <= TSREG_REGSET == "SET"; else if (oce) treg <= TSDATA0;
		end else begin
			always @(posedge iclk) if (ilsr) inff <= FF_REGSET == "SET"; else if (ice) inff <= PADDI;
			always @(posedge oclk) if (olsr) oreg <= OUTREG_REGSET == "SET"; else if (oce) oreg <= TXDATA0;
			always @(posedge oclk) if (olsr) treg <= TSREG_REGSET == "SET"; else if (oce) treg <= TSDATA0;
		end
	endgenerate
	assign INFF = inff;
	assign INDD = PADDI;
	// gearboxes
	wire [6:0] rx2, rx7; wire rx1a, rx1b, tx1, tx2, tx7, txs, txd, txt;
	ecp5_iddrx1_core i1 (PADDI, iclk, ilsr, rx1a, rx1b);
	ecp5_iddrn_core #(4) i2 (PADDI, ECLK, iclk, ilsr, SLIP === 1'b1, rx2[3:0]);
	ecp5_iddrn_core #(7) i7 (PADDI, ECLK, iclk, ilsr, SLIP === 1'b1, rx7);
	ecp5_oddrx1_core o1 (TXDATA0, TXDATA1, oclk, olsr, tx1);
	ecp5_oddrn_core #(4) o2 ({TXDATA3, TXDATA2, TXDATA1, TXDATA0}, ECLK, oclk, olsr, tx2);
	ecp5_oddrn_core #(7) o7 ({TXDATA6, TXDATA5, TXDATA4, TXDATA3, TXDATA2, TXDATA1, TXDATA0}, ECLK, oclk, olsr, tx7);
	ecp5_oddrn_core #(4) os ({TXDATA2, TXDATA2, TXDATA0, TXDATA0}, ECLK, oclk, olsr, txs);
	ecp5_oddrn_core #(4) ot ({TSDATA1, TSDATA1, TSDATA0, TSDATA0}, ECLK, oclk, olsr, txt);
	wire x1 = MODE == "IDDRX1_ODDRX1";
	wire ix2 = (MODE == "IDDRXN" || MODE == "ODDRXN") && IDDRXN_MODE == "IDDRX2" || MODE == "MIDDRX_MODDRX" && MIDDRX_MODE == "MIDDRX2";
	wire ix7 = (MODE == "IDDRXN" || MODE == "ODDRXN") && IDDRXN_MODE == "IDDR71";
	assign RXDATA0 = x1 ? rx1a : ix2 ? rx2[0] : ix7 ? rx7[0] : 1'bx;
	assign RXDATA1 = x1 ? rx1b : ix2 ? rx2[1] : ix7 ? rx7[1] : 1'bx;
	assign RXDATA2 = ix2 ? rx2[2] : ix7 ? rx7[2] : 1'bx;
	assign RXDATA3 = ix2 ? rx2[3] : ix7 ? rx7[3] : 1'bx;
	assign RXDATA4 = ix7 ? rx7[4] : 1'bx;
	assign RXDATA5 = ix7 ? rx7[5] : 1'bx;
	assign RXDATA6 = ix7 ? rx7[6] : 1'bx;
	assign IOLDO = MODE == "IDDRX1_ODDRX1" ? tx1
		: MODE == "ODDRXN" && ODDRXN_MODE == "ODDRX2" ? tx2 : MODE == "ODDRXN" && ODDRXN_MODE == "ODDR71" ? tx7
		: MODE == "MIDDRX_MODDRX" && MODDRX_MODE == "MOSHX2" ? txs : MODE == "MIDDRX_MODDRX" && MODDRX_MODE == "MODDRX2" ? tx2
		: OUTREG_OUTREGMODE == "FF" ? oreg : DELAY_OUTDEL == "ENABLED" ? TXDATA0 : 1'bx;
	assign IOLTO = MTDDRX_MODE == "MTSHX2" ? txt : TSREG_OUTREGMODE == "FF" ? treg : 1'bx;
	assign IOLDOD = IOLDO;
	ecp5_standin #(3, 1, "DELAY") s ({DIRECTION, MOVE, LOADN}, CFLAG);
endmodule

// -------- no behaviour: the check stops loudly when a design uses one

module ECP5_HARD_DCU;
	initial begin $display("FATAL: DCU not modelled"); $finish; end
endmodule

module DCUA;
	initial begin $display("FATAL: DCU not modelled"); $finish; end
endmodule

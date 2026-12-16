// Stand-ins for Nexus clock blocks in the functional check (scripts/check_nexus.sh), the same on the RTL side (DCC, PLL, OSCA) and the decompiled side (NX_DCC, NX_PLL, NX_OSC) (ISC).
// Not from a vendor file. The gate holds its enable while the clock is high, so a change of CE cannot cut a clock pulse short: assumed, not measured on silicon.
// nextpnr sets the gate feature for every DCC cell whatever its DCCEN parameter ("explicit DCC cell implies a clock buffer"), so DCC gates here whatever DCCEN says.
`timescale 1ns / 1ps

module NX_DCC(input CLKI, CE, output CLKO);
	reg en = 1'b0;
	always @(CLKI or CE)
		if (!CLKI)
			en = CE;
	// a constant enable has no event: take it once the start values have settled, so both sides start alike
	initial begin
		#0;
		if (!CLKI)
			en = CE;
	end
	assign CLKO = CLKI & en;
endmodule

module DCC(input CLKI, CE, output CLKO);
	parameter DCCEN = "0";
	NX_DCC g(.CLKI(CLKI), .CE(CE), .CLKO(CLKO));
endmodule

// DCS, the clock switch, in its static modes (tools/nexus_vlog.py emit_dcs): BUF0 passes CLK0, BUF1 CLK1, GND and VCC hold the output, as the database names
// the options. The dynamic modes (DCS, DCS_1, BUFGCECLK*) hand over on SEL glitch-free, with a timing no open source gives: their output is unknown here, so a
// design that uses one fails the check (the decoder refuses them anyway). DCSMODE's default is the library's (Yosys' cells_bb_nexus.v): GND.
module NX_DCS(input CLK0, CLK1, SEL, SELFORCE, output DCSOUT);
	parameter DCSMODE = "GND";
	assign DCSOUT = DCSMODE == "BUF0" ? CLK0 : DCSMODE == "BUF1" ? CLK1 : DCSMODE == "VCC" ? 1'b1 : DCSMODE == "GND" ? 1'b0 : 1'bx;
endmodule
module DCS(input CLK0, CLK1, SEL, SELFORCE, output DCSOUT);
	parameter DCSMODE = "GND";
	NX_DCS #(.DCSMODE(DCSMODE)) s(.CLK0(CLK0), .CLK1(CLK1), .SEL(SEL), .SELFORCE(SELFORCE), .DCSOUT(DCSOUT));
endmodule

// LOCK of the PLL stand-ins: high after 4 REFCK edges out of reset. Not the PLL's timing (no open source gives it).
module NX_PLL_STANDIN(input REFCK, RST, output LOCK);
	reg [2:0] n = 0;
	always @(posedge REFCK or posedge RST)
		if (RST) n <= 0;
		else if (n != 4) n <= n + 1;
	assign LOCK = n == 4;
endmodule

// PLL stand-in of the decompiled side: pins as the Oxide database names them on PLL_CORE, settings as decoded from the IP bus (every name declared,
// compared by scripts/equiv_nexus.py). Clock outputs follow REFCK; LOCK and INTLOCK rise after 4 REFCK edges out of PLLRESET; other outputs 0.
module NX_PLL(
	input BINACT0, input BINACT1, input BINTEST0, input BINTEST1, input CIBDIR, input CIBDSEL0, input CIBDSEL1, input CIBDSEL2, input CIBLDREG,
	input CIBROT, input DIRDELP1, input DIRDEL, input ENCLKOP, input ENCLKOS2, input ENCLKOS3, input ENCLKOS4, input ENCLKOS5, input ENCLKOS,
	input ENEXT, input FBKCK, input GRAYACT0, input GRAYACT1, input GRAYACT2, input GRAYACT3, input GRAYACT4, input GRAYTEST0, input GRAYTEST1,
	input GRAYTEST2, input GRAYTEST3, input GRAYTEST4, input LEGACY, input LMMICLK, input LMMIOFFSET0, input LMMIOFFSET1, input LMMIOFFSET2,
	input LMMIOFFSET3, input LMMIOFFSET4, input LMMIOFFSET5, input LMMIOFFSET6, input LMMIREQUEST, input LMMIRESETN, input LMMIWDATA0, input LMMIWDATA1,
	input LMMIWDATA2, input LMMIWDATA3, input LMMIWDATA4, input LMMIWDATA5, input LMMIWDATA6, input LMMIWDATA7, input LMMIWRRDN, input OPCGLDCK,
	input PLLPDN, input PLLRESET, input REFCK, input REFDETRESET, input ROTDELP1, input ROTDEL, input SCANCLK, input SCANRST, input STDBY, input ZRSEL3,
	output CLKOP, output CLKOS2, output CLKOS3, output CLKOS4, output CLKOS5, output CLKOS, output CLKOUTDL, output INTFBK0, output INTFBK1,
	output INTFBK2, output INTFBK3, output INTFBK4, output INTFBK5, output INTLOCK, output LEGRDYN, output LMMIRDATA0, output LMMIRDATA1,
	output LMMIRDATA2, output LMMIRDATA3, output LMMIRDATA4, output LMMIRDATA5, output LMMIRDATA6, output LMMIRDATA7, output LMMIRDATAVALID,
	output LMMIREADY, output LOCK, output PFDDN, output PFDUP, output REFDETLOS, output REFMUXCK, output REGQA, output REGQB1, output REGQB);
	parameter BW_CTL_BIAS = ""; parameter CLKMUX_FB = ""; parameter CLKOP_TRIM = ""; parameter CLKOS2_TRIM = ""; parameter CLKOS3_TRIM = "";
	parameter CLKOS4_TRIM = ""; parameter CLKOS5_TRIM = ""; parameter CLKOS_TRIM = ""; parameter CRIPPLE = ""; parameter CSET = ""; parameter DELA = "";
	parameter DELAY_CTRL = ""; parameter DELB = ""; parameter DELC = ""; parameter DELD = ""; parameter DELE = ""; parameter DELF = "";
	parameter DIRECTION = ""; parameter DIVA = ""; parameter DIVB = ""; parameter DIVC = ""; parameter DIVD = ""; parameter DIVE = "";
	parameter DIVF = ""; parameter DIV_DEL = ""; parameter DYN_SEL = ""; parameter DYN_SOURCE = ""; parameter ENABLE_SYNC = "";
	parameter ENCLK_CLKOP = ""; parameter ENCLK_CLKOS = ""; parameter ENCLK_CLKOS2 = ""; parameter ENCLK_CLKOS3 = ""; parameter ENCLK_CLKOS4 = "";
	parameter ENCLK_CLKOS5 = ""; parameter FAST_LOCK_EN = ""; parameter FBK_CUR_BLE = ""; parameter FBK_EDGE_SEL = ""; parameter FBK_IF_TIMING_CTL = "";
	parameter FBK_INTEGER_MODE = ""; parameter FBK_MASK = ""; parameter FBK_MMD_DIG = ""; parameter FBK_MMD_PULS_CTL = ""; parameter FBK_MODE = "";
	parameter FBK_PI_BYPASS = ""; parameter FBK_PI_RC = ""; parameter FBK_PR_CC = ""; parameter FBK_PR_IC = ""; parameter FBK_RSV = "";
	parameter FLOAT_CP = ""; parameter FLOCK_CTRL = ""; parameter FLOCK_EN = ""; parameter FLOCK_SRC_SEL = ""; parameter FORCE_FILTER = "";
	parameter IPI_CMP = ""; parameter IPI_CMPN = ""; parameter IPI_COMP_EN = ""; parameter IPP_CTRL = ""; parameter IPP_SEL = ""; parameter I_CTRL = "";
	parameter KP_VCO = ""; parameter LDT_INT_LOCK_STICKY = ""; parameter LDT_LOCK = ""; parameter LDT_LOCK_SEL = ""; parameter LEGACY_ATT = "";
	parameter LOAD_REG = ""; parameter MFGOUT1_SEL = ""; parameter MFGOUT2_SEL = ""; parameter MFG_CTRL = ""; parameter MFG_SEL = "";
	parameter OPENLOOP_EN = ""; parameter PHIA = ""; parameter PHIB = ""; parameter PHIC = ""; parameter PHID = ""; parameter PHIE = "";
	parameter PHIF = ""; parameter PLLPDN_EN = ""; parameter PLLPD_N = ""; parameter PLLRESET_ENA = ""; parameter REFIN_RESET = "";
	parameter REF_INTEGER_MODE = ""; parameter REF_MASK = ""; parameter REF_MMD_DIG = ""; parameter REF_MMD_IN = ""; parameter REF_MMD_PULS_CTL = "";
	parameter REF_TIMING_CTL = ""; parameter RESET_LF = ""; parameter ROTATE = ""; parameter SEL_OUTA = ""; parameter SEL_OUTB = "";
	parameter SEL_OUTC = ""; parameter SEL_OUTD = ""; parameter SEL_OUTE = ""; parameter SEL_OUTF = ""; parameter SLEEP = ""; parameter SSC_DELTA = "";
	parameter SSC_DELTA_CTL = ""; parameter SSC_DITHER = ""; parameter SSC_EN_CENTER_IN = ""; parameter SSC_EN_SDM = ""; parameter SSC_EN_SSC = "";
	parameter SSC_F_CODE = ""; parameter SSC_N_CODE = ""; parameter SSC_ORDER = ""; parameter SSC_PI_BYPASS = ""; parameter SSC_REG_WEIGHTING_SEL = "";
	parameter SSC_SQUARE_MODE = ""; parameter SSC_STEP_IN = ""; parameter SSC_TBASE = ""; parameter STDBY_ATT = ""; parameter TRIMOP_BYPASS_N = "";
	parameter TRIMOS2_BYPASS_N = ""; parameter TRIMOS3_BYPASS_N = ""; parameter TRIMOS4_BYPASS_N = ""; parameter TRIMOS5_BYPASS_N = "";
	parameter TRIMOS_BYPASS_N = ""; parameter V2I_1V_EN = ""; parameter V2I_KVCO_SEL = ""; parameter V2I_PP_ICTRL = ""; parameter V2I_PP_RES = "";
	NX_PLL_STANDIN s(.REFCK(REFCK), .RST(PLLRESET), .LOCK(LOCK));
	assign INTLOCK = LOCK;
	assign CLKOP = REFCK;
	assign CLKOS2 = REFCK;
	assign CLKOS3 = REFCK;
	assign CLKOS4 = REFCK;
	assign CLKOS5 = REFCK;
	assign CLKOS = REFCK;
	assign CLKOUTDL = 1'b0;
	assign INTFBK0 = REFCK;
	assign INTFBK1 = REFCK;
	assign INTFBK2 = REFCK;
	assign INTFBK3 = REFCK;
	assign INTFBK4 = REFCK;
	assign INTFBK5 = REFCK;
	assign LEGRDYN = 1'b0;
	assign LMMIRDATA0 = 1'b0;
	assign LMMIRDATA1 = 1'b0;
	assign LMMIRDATA2 = 1'b0;
	assign LMMIRDATA3 = 1'b0;
	assign LMMIRDATA4 = 1'b0;
	assign LMMIRDATA5 = 1'b0;
	assign LMMIRDATA6 = 1'b0;
	assign LMMIRDATA7 = 1'b0;
	assign LMMIRDATAVALID = 1'b0;
	assign LMMIREADY = 1'b0;
	assign PFDDN = 1'b0;
	assign PFDUP = 1'b0;
	assign REFDETLOS = 1'b0;
	assign REFMUXCK = 1'b0;
	assign REGQA = 1'b0;
	assign REGQB1 = 1'b0;
	assign REGQB = 1'b0;
endmodule
// PLL stand-in of the RTL side: the ports and parameters of Yosys's black box (techlibs/lattice/cells_bb_nexus.v); the same behaviour as NX_PLL.
module PLL(INTFBKOP, INTFBKOS, INTFBKOS2, INTFBKOS3, INTFBKOS4, INTFBKOS5, DIR, DIRSEL, LOADREG, DYNROTATE, LMMICLK, LMMIRESET_N, LMMIREQUEST, LMMIWRRD_N, LMMIOFFSET, LMMIWDATA, LMMIRDATA, LMMIRDATAVALID, LMMIREADY, PLLPOWERDOWN_N, REFCK, CLKOP, CLKOS, CLKOS2, CLKOS3, CLKOS4, CLKOS5, ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, ENCLKOS4, ENCLKOS5, FBKCK, INTLOCK, LEGACY, LEGRDYN, LOCK, PFDDN, PFDUP, PLLRESET, STDBY, REFMUXCK, REGQA, REGQB, REGQB1, CLKOUTDL, ROTDEL, DIRDEL, ROTDELP1, GRAYTEST, BINTEST, DIRDELP1, GRAYACT, BINACT);
	parameter BW_CTL_BIAS = "0b0101"; parameter CLKOP_TRIM = "0b0000"; parameter CLKOS_TRIM = "0b0000"; parameter CLKOS2_TRIM = "0b0000";
	parameter CLKOS3_TRIM = "0b0000"; parameter CLKOS4_TRIM = "0b0000"; parameter CLKOS5_TRIM = "0b0000"; parameter CRIPPLE = "5P";
	parameter CSET = "40P"; parameter DELAY_CTRL = "200PS"; parameter DELA = "0"; parameter DELB = "0"; parameter DELC = "0"; parameter DELD = "0";
	parameter DELE = "0"; parameter DELF = "0"; parameter DIRECTION = "DISABLED"; parameter DIVA = "0"; parameter DIVB = "0"; parameter DIVC = "0";
	parameter DIVD = "0"; parameter DIVE = "0"; parameter DIVF = "0"; parameter DYN_SEL = "0b000"; parameter DYN_SOURCE = "STATIC";
	parameter ENCLK_CLKOP = "DISABLED"; parameter ENCLK_CLKOS = "DISABLED"; parameter ENCLK_CLKOS2 = "DISABLED"; parameter ENCLK_CLKOS3 = "DISABLED";
	parameter ENCLK_CLKOS4 = "DISABLED"; parameter ENCLK_CLKOS5 = "DISABLED"; parameter ENABLE_SYNC = "DISABLED"; parameter FAST_LOCK_EN = "ENABLED";
	parameter V2I_1V_EN = "DISABLED"; parameter FBK_CUR_BLE = "0b00000000"; parameter FBK_EDGE_SEL = "POSITIVE"; parameter FBK_IF_TIMING_CTL = "0b00";
	parameter FBK_INTEGER_MODE = "DISABLED"; parameter FBK_MASK = "0b00001000"; parameter FBK_MMD_DIG = "8"; parameter FBK_MMD_PULS_CTL = "0b0000";
	parameter FBK_MODE = "0b00"; parameter FBK_PI_BYPASS = "NOT_BYPASSED"; parameter FBK_PI_RC = "0b1100"; parameter FBK_PR_CC = "0b0000";
	parameter FBK_PR_IC = "0b1000"; parameter FLOAT_CP = "DISABLED"; parameter FLOCK_CTRL = "2X"; parameter FLOCK_EN = "ENABLED";
	parameter FLOCK_SRC_SEL = "REFCLK"; parameter FORCE_FILTER = "DISABLED"; parameter I_CTRL = "10UA"; parameter IPI_CMP = "0b1000";
	parameter IPI_CMPN = "0b0011"; parameter IPI_COMP_EN = "DISABLED"; parameter IPP_CTRL = "0b1000"; parameter IPP_SEL = "0b1111";
	parameter KP_VCO = "0b11001"; parameter LDT_INT_LOCK_STICKY = "DISABLED"; parameter LDT_LOCK = "1536CYC"; parameter LDT_LOCK_SEL = "U_FREQ";
	parameter LEGACY_ATT = "DISABLED"; parameter LOAD_REG = "DISABLED"; parameter OPENLOOP_EN = "DISABLED"; parameter PHIA = "0"; parameter PHIB = "0";
	parameter PHIC = "0"; parameter PHID = "0"; parameter PHIE = "0"; parameter PHIF = "0"; parameter PLLPDN_EN = "DISABLED";
	parameter PLLPD_N = "UNUSED"; parameter PLLRESET_ENA = "DISABLED"; parameter REF_INTEGER_MODE = "DISABLED"; parameter REF_MASK = "0b00000000";
	parameter REF_MMD_DIG = "8"; parameter REF_MMD_IN = "0b00001000"; parameter REF_MMD_PULS_CTL = "0b0000"; parameter REF_TIMING_CTL = "0b00";
	parameter REFIN_RESET = "SET"; parameter RESET_LF = "DISABLED"; parameter ROTATE = "DISABLED"; parameter SEL_OUTA = "DISABLED";
	parameter SEL_OUTB = "DISABLED"; parameter SEL_OUTC = "DISABLED"; parameter SEL_OUTD = "DISABLED"; parameter SEL_OUTE = "DISABLED";
	parameter SEL_OUTF = "DISABLED"; parameter SLEEP = "DISABLED"; parameter SSC_DITHER = "DISABLED"; parameter SSC_EN_CENTER_IN = "DOWN_TRIANGLE";
	parameter SSC_EN_SDM = "DISABLED"; parameter SSC_EN_SSC = "DISABLED"; parameter SSC_F_CODE = "0b000000000000000";
	parameter SSC_N_CODE = "0b000010100"; parameter SSC_ORDER = "SDM_ORDER2"; parameter SSC_PI_BYPASS = "NOT_BYPASSED";
	parameter SSC_REG_WEIGHTING_SEL = "0b000"; parameter SSC_SQUARE_MODE = "DISABLED"; parameter SSC_STEP_IN = "0b0000000";
	parameter SSC_TBASE = "0b000000000000"; parameter STDBY_ATT = "DISABLED"; parameter TRIMOP_BYPASS_N = "BYPASSED";
	parameter TRIMOS_BYPASS_N = "BYPASSED"; parameter TRIMOS2_BYPASS_N = "BYPASSED"; parameter TRIMOS3_BYPASS_N = "BYPASSED";
	parameter TRIMOS4_BYPASS_N = "BYPASSED"; parameter TRIMOS5_BYPASS_N = "BYPASSED"; parameter V2I_KVCO_SEL = "85"; parameter V2I_PP_ICTRL = "0b00110";
	parameter V2I_PP_RES = "10K"; parameter CLKMUX_FB = "CMUX_CLKOP"; parameter SEL_FBK = "DIVA"; parameter DIV_DEL = "0b0000001";
	parameter PHASE_SEL_DEL = "0b000"; parameter PHASE_SEL_DEL_P1 = "0b000"; parameter EXTERNAL_DIVIDE_FACTOR = "0";
	output INTFBKOP;
	output INTFBKOS;
	output INTFBKOS2;
	output INTFBKOS3;
	output INTFBKOS4;
	output INTFBKOS5;
	input DIR;
	input [2:0] DIRSEL;
	input LOADREG;
	input DYNROTATE;
	input LMMICLK;
	input LMMIRESET_N;
	input LMMIREQUEST;
	input LMMIWRRD_N;
	input [6:0] LMMIOFFSET;
	input [7:0] LMMIWDATA;
	output [7:0] LMMIRDATA;
	output LMMIRDATAVALID;
	output LMMIREADY;
	input PLLPOWERDOWN_N;
	input REFCK;
	output CLKOP;
	output CLKOS;
	output CLKOS2;
	output CLKOS3;
	output CLKOS4;
	output CLKOS5;
	input ENCLKOP;
	input ENCLKOS;
	input ENCLKOS2;
	input ENCLKOS3;
	input ENCLKOS4;
	input ENCLKOS5;
	input FBKCK;
	output INTLOCK;
	input LEGACY;
	output LEGRDYN;
	output LOCK;
	output PFDDN;
	output PFDUP;
	input PLLRESET;
	input STDBY;
	output REFMUXCK;
	output REGQA;
	output REGQB;
	output REGQB1;
	output CLKOUTDL;
	input ROTDEL;
	input DIRDEL;
	input ROTDELP1;
	input [4:0] GRAYTEST;
	input [1:0] BINTEST;
	input DIRDELP1;
	input [4:0] GRAYACT;
	input [1:0] BINACT;
	NX_PLL_STANDIN s(.REFCK(REFCK), .RST(PLLRESET), .LOCK(LOCK));
	assign INTLOCK = LOCK;
	assign INTFBKOP = REFCK;
	assign INTFBKOS = REFCK;
	assign INTFBKOS2 = REFCK;
	assign INTFBKOS3 = REFCK;
	assign INTFBKOS4 = REFCK;
	assign INTFBKOS5 = REFCK;
	assign LMMIRDATA = 0;
	assign LMMIRDATAVALID = 0;
	assign LMMIREADY = 0;
	assign CLKOP = REFCK;
	assign CLKOS = REFCK;
	assign CLKOS2 = REFCK;
	assign CLKOS3 = REFCK;
	assign CLKOS4 = REFCK;
	assign CLKOS5 = REFCK;
	assign LEGRDYN = 0;
	assign PFDDN = 0;
	assign PFDUP = 0;
	assign REFMUXCK = 0;
	assign REGQA = 0;
	assign REGQB = 0;
	assign REGQB1 = 0;
	assign CLKOUTDL = 0;
endmodule

// Oscillator stand-ins: OSCA (RTL side, ports as Yosys's black box) and NX_OSC (decompiled side, OSC_CORE's pins; the trim inputs are not read).
// HFCLKOUT and HFCLKCFG run with a 3.426 ns period, LFCLKOUT with 82.006 ns; neither edge meets a multiple of 10 ns within 400 us, so the testbench
// clock and these never change at one time step. The real frequencies (about 450 MHz / (HF_CLK_DIV + 1), 32 kHz) are not modelled. HFOUTEN low (taken while HF is low)
// stops HFCLKOUT; an unconnected HFOUTEN counts as high. HFSDCOUT is 0.
module NX_OSC_STANDIN(input HFOUTEN, output HFCLKOUT, LFCLKOUT, HFCLKCFG, HFSDCOUT);
	reg hf = 0, lf = 0;
	always #1.713 hf = ~hf;
	always #41.003 lf = ~lf;
	reg en = 1'b0;	// the enable is taken while the clock is low, so a change of HFOUTEN makes no edge of its own
	always @(hf or HFOUTEN)
		if (!hf)
			en = HFOUTEN !== 1'b0;
	assign HFCLKOUT = hf & en;
	assign HFCLKCFG = hf;
	assign LFCLKOUT = lf;
	assign HFSDCOUT = 1'b0;
endmodule

module NX_OSC(input HFOUTEN, HFSDSCEN, output HFCLKOUT, LFCLKOUT, HFCLKCFG, HFSDCOUT);
	parameter HF_OSC_EN = "", HF_FABRIC_EN = "", HFDIV_FABRIC_EN = "", LF_FABRIC_EN = "", LF_OUTPUT_EN = "", DTR_EN = "", DEBUG_N = "", HF_CLK_DIV = "", HF_SED_SEC_DIV = "";
	NX_OSC_STANDIN s(.HFOUTEN(HFOUTEN), .HFCLKOUT(HFCLKOUT), .LFCLKOUT(LFCLKOUT), .HFCLKCFG(HFCLKCFG), .HFSDCOUT(HFSDCOUT));
endmodule

module OSCA(input HFOUTEN, HFSDSCEN, output HFCLKOUT, LFCLKOUT, HFCLKCFG, HFSDCOUT);
	parameter HF_CLK_DIV = "1", HF_SED_SEC_DIV = "1", HF_OSC_EN = "ENABLED", LF_OUTPUT_EN = "DISABLED";
	NX_OSC_STANDIN s(.HFOUTEN(HFOUTEN), .HFCLKOUT(HFCLKOUT), .LFCLKOUT(LFCLKOUT), .HFCLKCFG(HFCLKCFG), .HFSDCOUT(HFSDCOUT));
endmodule

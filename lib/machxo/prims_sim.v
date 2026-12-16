// prims_sim.v (ISC): behaviour for scripts/check_machxo.sh of the MachXO2 / XO3 / XO3D primitives Yosys' cells_sim leaves out. The same
// models serve the RTL and the decompiled bitstream, so the check shows that the bitstream holds the instance's settings and connections,
// never that the model is what the silicon does. They are read from the primitive's documented behaviour, not from a vendor model.
`timescale 1ns / 1ps

// The oscillator: nominal frequency, starts at time 0, stopped by STDBY. The real frequency is +-5.5 % or so: the check is exact on
// the setting and blind to the tolerance.
module OSCH(input STDBY, output reg OSC = 0, output SEDSTDBY);
	parameter NOM_FREQ = "2.08";
	real f = 0;
	initial begin
		if ($sscanf(NOM_FREQ, "%f", f) != 1 || f <= 0.0) $fatal(1, "OSCH %m: NOM_FREQ %s", NOM_FREQ);
		forever #(500.0 / f) OSC = STDBY === 1'b1 ? 1'b0 : ~OSC;
	end
	assign SEDSTDBY = 1'b0;
endmodule

module OSCJ(input STDBY, output OSC, output SEDSTDBY, output OSCESB);
	parameter NOM_FREQ = "2.08";
	OSCH #(.NOM_FREQ(NOM_FREQ)) o (.STDBY(STDBY), .OSC(OSC), .SEDSTDBY(SEDSTDBY));
	assign OSCESB = OSC;
endmodule

// The PLL as an ideal clock generator: VCO = CLKI x CLKFB_DIV x (divider of the feedback output) / CLKI_DIV, an output = VCO / its divider,
// phase = (CPHASE + FPHASE / 8) VCO periods. LOCK after 8 periods of CLKI; RST stops it. With a feedback path over the fabric
// (FEEDBK_PATH CLKOP, CLKOS, ...) CLKFB must really carry that output, otherwise LOCK and the outputs read x. Not modelled and stopping the
// simulation: fractional division, dynamic phase, the Wishbone port.
module EHXPLLJ(input CLKI, CLKFB, PHASESEL1, PHASESEL0, PHASEDIR, PHASESTEP, LOADREG, STDBY, PLLWAKESYNC, RST, RESETM, RESETC, RESETD,
	input ENCLKOP, ENCLKOS, ENCLKOS2, ENCLKOS3, PLLCLK, PLLRST, PLLSTB, PLLWE, PLLDATI7, PLLDATI6, PLLDATI5, PLLDATI4, PLLDATI3, PLLDATI2,
	input PLLDATI1, PLLDATI0, PLLADDR4, PLLADDR3, PLLADDR2, PLLADDR1, PLLADDR0,
	output CLKOP, CLKOS, CLKOS2, CLKOS3, output reg LOCK = 0, output INTLOCK, REFCLK, PLLDATO7, PLLDATO6, PLLDATO5, PLLDATO4, PLLDATO3, PLLDATO2, PLLDATO1,
	output PLLDATO0, PLLACK, DPHSRC, CLKINTFB);
	parameter CLKI_DIV = 1, CLKFB_DIV = 1, CLKOP_DIV = 8, CLKOS_DIV = 8, CLKOS2_DIV = 8, CLKOS3_DIV = 8;
	parameter CLKOP_ENABLE = "ENABLED", CLKOS_ENABLE = "ENABLED", CLKOS2_ENABLE = "ENABLED", CLKOS3_ENABLE = "ENABLED";
	parameter VCO_BYPASS_A0 = "DISABLED", VCO_BYPASS_B0 = "DISABLED", VCO_BYPASS_C0 = "DISABLED", VCO_BYPASS_D0 = "DISABLED";
	parameter CLKOP_CPHASE = 0, CLKOS_CPHASE = 0, CLKOS2_CPHASE = 0, CLKOS3_CPHASE = 0, CLKOP_FPHASE = 0, CLKOS_FPHASE = 0, CLKOS2_FPHASE = 0, CLKOS3_FPHASE = 0;
	parameter FEEDBK_PATH = "CLKOP", FRACN_ENABLE = "DISABLED", FRACN_DIV = 0, CLKOP_TRIM_POL = "RISING", CLKOP_TRIM_DELAY = 0, CLKOS_TRIM_POL = "RISING", CLKOS_TRIM_DELAY = 0;
	parameter PLL_USE_WB = "DISABLED", PREDIVIDER_MUXA1 = 0, PREDIVIDER_MUXB1 = 0, PREDIVIDER_MUXC1 = 0, PREDIVIDER_MUXD1 = 0;
	parameter OUTDIVIDER_MUXA2 = "DIVA", OUTDIVIDER_MUXB2 = "DIVB", OUTDIVIDER_MUXC2 = "DIVC", OUTDIVIDER_MUXD2 = "DIVD";
	parameter PLL_LOCK_MODE = 0, STDBY_ENABLE = "DISABLED", DPHASE_SOURCE = "DISABLED", PLLRST_ENA = "DISABLED", MRST_ENA = "DISABLED", DCRST_ENA = "DISABLED", DDRST_ENA = "DISABLED", INTFB_WAKE = "DISABLED";
	localparam FBOUT = FEEDBK_PATH == "CLKOS" || FEEDBK_PATH == "INT_OS" ? CLKOS_DIV : FEEDBK_PATH == "CLKOS2" || FEEDBK_PATH == "INT_OS2" ? CLKOS2_DIV :
		FEEDBK_PATH == "CLKOS3" || FEEDBK_PATH == "INT_OS3" ? CLKOS3_DIV : CLKOP_DIV;
	localparam EXTFB = FEEDBK_PATH == "CLKOP" || FEEDBK_PATH == "CLKOS" || FEEDBK_PATH == "CLKOS2" || FEEDBK_PATH == "CLKOS3";
	real last = -1.0, tin = 0.0, tvco = 0.0;
	integer edges = 0;
	reg run = 0;
	reg [3:0] o = 0;
	initial if (FRACN_ENABLE == "ENABLED" || DPHASE_SOURCE == "ENABLED" || PLL_USE_WB == "ENABLED") $fatal(1, "EHXPLLJ %m: fractional, dynamic phase or Wishbone not modelled");
	always @(posedge CLKI) begin
		if (last >= 0.0) begin
			tin = $realtime - last;
			tvco = tin * CLKI_DIV / (1.0 * CLKFB_DIV * FBOUT);
		end
		last = $realtime;
		edges = edges + 1;
		if (edges == 8) run = 1;
	end
	initial begin wait (run); #(tvco * (CLKOP_CPHASE + CLKOP_FPHASE / 8.0)); forever #(tvco * CLKOP_DIV / 2.0) o[0] = ~o[0]; end
	initial begin wait (run); #(tvco * (CLKOS_CPHASE + CLKOS_FPHASE / 8.0)); forever #(tvco * CLKOS_DIV / 2.0) o[1] = ~o[1]; end
	initial begin wait (run); #(tvco * (CLKOS2_CPHASE + CLKOS2_FPHASE / 8.0)); forever #(tvco * CLKOS2_DIV / 2.0) o[2] = ~o[2]; end
	initial begin wait (run); #(tvco * (CLKOS3_CPHASE + CLKOS3_FPHASE / 8.0)); forever #(tvco * CLKOS3_DIV / 2.0) o[3] = ~o[3]; end
	wire on = run && RST !== 1'b1;
	// over the fabric: the same number of edges on CLKFB as on the output it should carry, read after each 64 of that output
	wire want = FBOUT == CLKOP_DIV && (FEEDBK_PATH == "CLKOP") ? o[0] : FEEDBK_PATH == "CLKOS" ? o[1] : FEEDBK_PATH == "CLKOS2" ? o[2] : FEEDBK_PATH == "CLKOS3" ? o[3] : o[0];
	integer ewant = 0, efb = 0;
	reg fbok = 1;
	always @(posedge want) if (on) begin
		ewant = ewant + 1;
		if (ewant % 64 == 0) begin
			if (EXTFB && efb < 60) fbok = 0;
			efb = 0;
		end
	end
	always @(posedge CLKFB) if (on) efb = efb + 1;
	wire bad = !fbok;
	always @* LOCK = bad ? 1'bx : on;
	assign INTLOCK = LOCK;
	assign CLKOP = bad ? 1'bx : on && CLKOP_ENABLE == "ENABLED" ? o[0] : 1'b0;
	assign CLKOS = bad ? 1'bx : on && CLKOS_ENABLE == "ENABLED" ? o[1] : 1'b0;
	assign CLKOS2 = bad ? 1'bx : on && CLKOS2_ENABLE == "ENABLED" ? o[2] : 1'b0;
	assign CLKOS3 = bad ? 1'bx : on && CLKOS3_ENABLE == "ENABLED" ? o[3] : 1'b0;
	assign CLKINTFB = want;
	assign REFCLK = CLKI;
	assign {PLLDATO7, PLLDATO6, PLLDATO5, PLLDATO4, PLLDATO3, PLLDATO2, PLLDATO1, PLLDATO0, PLLACK, DPHSRC} = 10'd0;
endmodule

// Global reset: on the RTL side the design's own reset is the behaviour, and Yosys ties that reset to the flip-flops' GSR when it is the same
// net (lattice_gsr); on the bitstream side MACHXO_GSR in tools/machxo_slice_sim.v acts on the flip-flops.
module GSR(input GSR); endmodule
module SGSR(input GSR, CLK); endmodule
module PUR(input PUR); endmodule
module START(input STARTCLK); endmodule
module TSALL(input TSALL); endmodule
module DCMA(input CLK0, CLK1, SEL, output DCMOUT); assign DCMOUT = SEL ? CLK1 : CLK0; endmodule
// clock buffer into the global network (the decompiled bitstream's MACHXO_DCC, tools/machxo_slice_sim.v): CE gates the clock
// (CE taken on the clock's falling edge: a glitch-free gate, an enable that changes with the clock high takes effect at the next cycle;
// the same model as MACHXO_DCC, tools/machxo_slice_sim.v; an assumption, results/machxo-coverage.md section 7)
module DCCA(input CLKI, input CE, output CLKO); reg en = 1'b1; always @(negedge CLKI) en <= CE; assign CLKO = CLKI & en; endmodule
module DELAYE(input A, output Z); parameter DEL_MODE = "USER_DEFINED"; parameter DEL_VALUE = 0; assign Z = A; endmodule

// The IO register block's DDR: Q0 is the data of the rising edge, Q1 of the falling edge before it... both given at the rising edge. Common to
// IDDRXE and the IOLOGIC model in tools/machxo_slice_sim.v.
module IDDRXE(input D, SCLK, RST, output reg Q0 = 0, output reg Q1 = 0);
	parameter GSR = "ENABLED";
	reg neg = 0, pos = 0;
	always @(negedge SCLK or posedge RST) if (RST) neg <= 0; else neg <= D;
	always @(posedge SCLK or posedge RST)
		if (RST) begin pos <= 0; Q0 <= 0; Q1 <= 0; end
		else begin pos <= D; Q0 <= pos; Q1 <= neg; end
endmodule

// D0 goes out in the half period after the rising edge, D1 in the one after the falling edge; inputs taken at the rising edge.
module ODDRXE(input D0, D1, SCLK, RST, output Q);
	parameter GSR = "ENABLED";
	reg r0 = 0, r1 = 0, h1 = 0;
	always @(posedge SCLK or posedge RST) if (RST) begin r0 <= 0; r1 <= 0; end else begin r0 <= D0; r1 <= D1; end
	always @(negedge SCLK or posedge RST) if (RST) h1 <= 0; else h1 <= r1;
	assign Q = SCLK ? r0 : h1;
endmodule

// Edge clocks and gearing (x2, x4, 7:1). Behavioural, and shared by the netlist's cells and the IOLOGIC model in tools/machxo_slice_sim.v: the
// check proves the connections and settings. The bit order and the word slip follow the cells' description, not measured timing on a part.
module ECLKSYNCA(input ECLKI, STOP, output ECLKO);
	reg stop = 0;
	always @(negedge ECLKI) stop <= STOP;	// stops and starts while the clock is low
	assign ECLKO = ECLKI & ~stop;
endmodule

module ECLKBRIDGECS(input CLK0, CLK1, SEL, output ECSOUT);
	assign ECSOUT = SEL ? CLK1 : CLK0;
endmodule

// CDIV1: CLKI. CDIVX: CLKI divided by 2, 3.5 or 4, counted in half periods of CLKI. ALIGNWD high at a rising edge of CLKI: the count holds for
// that period (one bit of word slip in the gearing it clocks).
module CLKDIVC(input RST, CLKI, ALIGNWD, output CDIV1, CDIVX);
	parameter GSR = "DISABLED";
	parameter DIV = "2.0";
	localparam integer H = DIV == "2.0" ? 4 : DIV == "3.5" ? 7 : 8;
	integer n = 0;
	reg x = 0, skip = 0, last = 1'bx;
	// Blocking: CDIVX changes in the same scheduling step as the edge of CLKI, as a clock would, so what it clocks samples data from before the
	// edge. Only 0 <-> 1 counts as an edge (a clock that reaches here through other models starts from x).
	always @(CLKI or posedge RST)
		if (RST) begin n = 0; x = 0; skip = 0; last = CLKI; end
		else begin
			if ((CLKI === 1'b0 || CLKI === 1'b1) && last === ~CLKI) begin
				if (CLKI && ALIGNWD) skip = 1;
				else if (skip) skip = 0;
				else begin n = (n + 1) % H; x = n < (H + 1) / 2; end
			end
			last = CLKI;
		end
	assign CDIV1 = CLKI;
	assign CDIVX = x;
endmodule

// N bits of D, one at each edge of ECLK; at each rising edge of SCLK the word, oldest bit in Q[0]. ALIGNWD high at that edge: the next words start
// one bit later.
module MACHXO_GEARIN #(parameter N = 4) (input D, ECLK, SCLK, RST, ALIGNWD, output reg [N-1:0] Q = 0);
	reg [2*N-1:0] s = 0;	// s[0] the newest
	reg last = 1'bx;	// only 0 <-> 1 is an edge of ECLK
	integer off = 0, i;
	always @(ECLK or posedge RST) begin
		if (RST) s <= 0;
		else if ((ECLK === 1'b0 || ECLK === 1'b1) && last === ~ECLK) s <= {s[2*N-2:0], D};
		last = ECLK;
	end
	always @(posedge SCLK or posedge RST)
		if (RST) begin Q <= 0; off <= 0; end
		else begin
			for (i = 0; i < N; i = i + 1)
				Q[i] <= s[off + N - 1 - i];
			if (ALIGNWD)
				off <= (off + 1) % N;
		end
endmodule

// The word taken at each rising edge of SCLK, sent D[0] first, one bit at each edge of ECLK from the next edge on.
module MACHXO_GEAROUT #(parameter N = 4) (input [N-1:0] D, input ECLK, SCLK, RST, output Q);
	reg [N-1:0] w = 0, cur = 0;
	reg t = 0, seen = 0, q = 0, last = 1'bx;	// only 0 <-> 1 is an edge of ECLK
	integer k = 0;
	always @(posedge SCLK or posedge RST) if (RST) begin w <= 0; t <= 0; end else begin w <= D; t <= ~t; end
	always @(ECLK or posedge RST) begin
		if (RST) begin cur <= 0; seen <= 0; q <= 0; k <= 0; end
		else if ((ECLK === 1'b0 || ECLK === 1'b1) && last === ~ECLK) begin
			if (t != seen) begin seen <= t; cur <= w; q <= w[0]; k <= 1; end
			else begin q <= k < N ? cur[k] : 1'b0; k <= k < N ? k + 1 : k; end
		end
		last = ECLK;
	end
	assign Q = q;
endmodule

module IDDRX2E(input D, ECLK, SCLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3);
	parameter GSR = "ENABLED";
	MACHXO_GEARIN #(4) g (.D(D), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .ALIGNWD(ALIGNWD), .Q({Q3, Q2, Q1, Q0}));
endmodule

module IDDRX4B(input D, ECLK, SCLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3, Q4, Q5, Q6, Q7);
	parameter GSR = "ENABLED";
	MACHXO_GEARIN #(8) g (.D(D), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .ALIGNWD(ALIGNWD), .Q({Q7, Q6, Q5, Q4, Q3, Q2, Q1, Q0}));
endmodule

module IDDRX71A(input D, ECLK, SCLK, RST, ALIGNWD, output Q0, Q1, Q2, Q3, Q4, Q5, Q6);
	parameter GSR = "ENABLED";
	MACHXO_GEARIN #(7) g (.D(D), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .ALIGNWD(ALIGNWD), .Q({Q6, Q5, Q4, Q3, Q2, Q1, Q0}));
endmodule

module ODDRX2E(input D0, D1, D2, D3, ECLK, SCLK, RST, output Q);
	parameter GSR = "ENABLED";
	MACHXO_GEAROUT #(4) g (.D({D3, D2, D1, D0}), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .Q(Q));
endmodule

module ODDRX4B(input D0, D1, D2, D3, D4, D5, D6, D7, ECLK, SCLK, RST, output Q);
	parameter GSR = "ENABLED";
	MACHXO_GEAROUT #(8) g (.D({D7, D6, D5, D4, D3, D2, D1, D0}), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .Q(Q));
endmodule

module ODDRX71A(input D0, D1, D2, D3, D4, D5, D6, ECLK, SCLK, RST, output Q);
	parameter GSR = "ENABLED";
	MACHXO_GEAROUT #(7) g (.D({D6, D5, D4, D3, D2, D1, D0}), .ECLK(ECLK), .SCLK(SCLK), .RST(RST), .Q(Q));
endmodule

// FIFO8KB: 9216 bits, written DATA_WIDTH_W bits at a time at the rising edge of CLKW (WE, the write chip selects matching CSDECODE_W, not
// full), read DATA_WIDTH_R bits at the rising edge of CLKR (RE, CSDECODE_R, not empty), the oldest first, DO[0] its first bit. REGMODE
// OUTREG: one more register, enabled by ORE. RST clears both pointers and the outputs, RPRST the read pointer. Flags from the fill level
// in bits: EF below one read word, FF when FULLPOINTER is reached (0: when one more write word does not fit), AEF at or below AEPOINTER,
// AFF at or above AFPOINTER (0: never). FULLI and EMPTYI (cascade inputs): with FULLIMUX / EMPTYIMUX "FULLI" / "EMPTYI" they also stop
// writes / reads. Shared by the netlist's FIFO8KB and the bitstream's EBR in FIFO8KB mode (tools/machxo_ebr_sim.v): the check proves
// the connections and settings, the flag thresholds as the cell's description has them, not measured on a part. An unrouted chip select
// (z) matches its decode: the vendor flow leaves constant chip selects unrouted.
module MACHXO_FIFO_CORE(input [17:0] DI, input [1:0] CSW, CSR, input WE, RE, ORE, CLKW, CLKR, RST, RPRST, FULLI, EMPTYI,
	output [17:0] DO, output EF, AEF, AFF, FF);
	parameter DATA_WIDTH_W = 18, DATA_WIDTH_R = 18, REGMODE = "NOREG", CSDECODE_W = "0b11", CSDECODE_R = "0b11";
	parameter AEPOINTER = "0b00000000000000", AFPOINTER = "0b00000000000000", FULLPOINTER = "0b00000000000000";
	parameter FULLIMUX = "FULLI", EMPTYIMUX = "EMPTYI";
	function integer bin(input [8*20-1:0] s);	// "0b..." -> value
		integer i; begin bin = 0; for (i = 19; i >= 0; i = i - 1) if (s[8*i +: 8] == "0" || s[8*i +: 8] == "1") bin = bin * 2 + (s[8*i +: 8] == "1"); end
	endfunction
	localparam integer WW = DATA_WIDTH_W, WR = DATA_WIDTH_R, AE = bin(AEPOINTER), AF = bin(AFPOINTER), FP = bin(FULLPOINTER);
	localparam [1:0] CW = bin(CSDECODE_W), CR = bin(CSDECODE_R);
	reg [9215:0] mem = 0;
	integer wp = 0, rp = 0, i;
	wire signed [31:0] fill = wp - rp;
	assign EF = fill < WR, FF = FP ? fill >= FP : fill + WW > 9216, AEF = fill <= AE, AFF = AF ? fill >= AF : 1'b0;
	// a chip select left unrouted (z, the bitstream side: constant chip selects stay unrouted) matches its decode
	wire csw = (CSW[0] === 1'bz || CSW[0] == CW[0]) && (CSW[1] === 1'bz || CSW[1] == CW[1]);
	wire csr = (CSR[0] === 1'bz || CSR[0] == CR[0]) && (CSR[1] === 1'bz || CSR[1] == CR[1]);
	wire wr = WE && csw && !FF && !(FULLIMUX == "FULLI" && FULLI === 1'b1), rd = RE && csr && !EF && !(EMPTYIMUX == "EMPTYI" && EMPTYI === 1'b1);
	reg [17:0] q = 0, r = 0;
	assign DO = REGMODE == "OUTREG" ? r : q;
	always @(posedge CLKW or posedge RST)
		if (RST) wp <= 0;
		else if (wr) begin for (i = 0; i < WW; i = i + 1) mem[(wp + i) % 9216] <= DI[i]; wp <= wp + WW; end
	always @(posedge CLKR or posedge RST or posedge RPRST)
		if (RST || RPRST) begin rp <= 0; q <= 0; if (RST) r <= 0; end
		else begin
			if (rd) begin for (i = 0; i < 18; i = i + 1) q[i] <= i < WR ? mem[(rp + i) % 9216] : 1'b0; rp <= rp + WR; end
			if (ORE) r <= q;
		end
endmodule

module FIFO8KB(input DI0, DI1, DI2, DI3, DI4, DI5, DI6, DI7, DI8, DI9, DI10, DI11, DI12, DI13, DI14, DI15, DI16, DI17,
	input CSW0, CSW1, CSR0, CSR1, WE, RE, ORE, CLKW, CLKR, RST, RPRST, FULLI, EMPTYI,
	output DO0, DO1, DO2, DO3, DO4, DO5, DO6, DO7, DO8, DO9, DO10, DO11, DO12, DO13, DO14, DO15, DO16, DO17, EF, AEF, AFF, FF);
	parameter DATA_WIDTH_W = 18, DATA_WIDTH_R = 18, REGMODE = "NOREG", RESETMODE = "ASYNC", ASYNC_RESET_RELEASE = "SYNC", GSR = "DISABLED";
	parameter CSDECODE_W = "0b11", CSDECODE_R = "0b11";
	parameter AEPOINTER = "0b00000000000000", AEPOINTER1 = "0b00000000000000", AFPOINTER = "0b00000000000000", AFPOINTER1 = "0b00000000000000";
	parameter FULLPOINTER = "0b00000000000000", FULLPOINTER1 = "0b00000000000000";
	MACHXO_FIFO_CORE #(.DATA_WIDTH_W(DATA_WIDTH_W), .DATA_WIDTH_R(DATA_WIDTH_R), .REGMODE(REGMODE), .CSDECODE_W(CSDECODE_W), .CSDECODE_R(CSDECODE_R),
		.AEPOINTER(AEPOINTER), .AFPOINTER(AFPOINTER), .FULLPOINTER(FULLPOINTER)) f (
		.DI({DI17, DI16, DI15, DI14, DI13, DI12, DI11, DI10, DI9, DI8, DI7, DI6, DI5, DI4, DI3, DI2, DI1, DI0}), .CSW({CSW1, CSW0}), .CSR({CSR1, CSR0}),
		.WE(WE), .RE(RE), .ORE(ORE), .CLKW(CLKW), .CLKR(CLKR), .RST(RST), .RPRST(RPRST), .FULLI(FULLI), .EMPTYI(EMPTYI),
		.DO({DO17, DO16, DO15, DO14, DO13, DO12, DO11, DO10, DO9, DO8, DO7, DO6, DO5, DO4, DO3, DO2, DO1, DO0}), .EF(EF), .AEF(AEF), .AFF(AFF), .FF(FF));
endmodule

// PLLREFCS: the PLL's reference clock select, a mux (SEL high: CLK1)
module PLLREFCS(input CLK0, CLK1, SEL, output PLLCSOUT);
	assign PLLCSOUT = SEL ? CLK1 : CLK0;
endmodule

// DQSDLLC: the master delay-locked loop of a side; DQSDEL is its delay code, carried on one dedicated wire to the DLLDELCs (and DQS
// cells) of its side. Modelled: LOCK rises 8 CLK edges after RST is released; DQSDEL a constant (the delay is analog)
module DQSDLLC(input CLK, RST, UDDCNTLN, FREEZE, output reg LOCK = 0, output DQSDEL);
	parameter DEL_ADJ = "PLUS"; parameter DEL_VAL = 0; parameter LOCK_SENSITIVITY = "LOW"; parameter FORCE_MAX_DELAY = "NO"; parameter GSR = "ENABLED";
	reg [2:0] n = 0;
	always @(posedge CLK or posedge RST)
		if (RST) begin n <= 0; LOCK <= 0; end
		else if (n != 3'd7) n <= n + 1'b1;
		else LOCK <= 1'b1;
	assign DQSDEL = 1'b0;
endmodule

// DLLDELC: a delay on a clock pad's path (set by DQSDEL at run time); modelled without delay
module DLLDELC(input CLKI, DQSDEL, output CLKO);
	parameter DEL_ADJ = "PLUS"; parameter DEL_VAL = 0;
	assign CLKO = CLKI;
endmodule

// The EFB (embedded function block): its Wishbone register file, set at configuration from the parameters with the image the bitstream
// carries (nextpnr patch 0018, tools/machxo_vlog.py; layout from the vendor flow's probes of 2026-11-16: primary I2C 0x40-0x43,
// secondary I2C 0x4A-0x4D, SPI 0x54-0x5D, timer 0x5E-0x6F), read and written over Wishbone, and the timer / counter. The I2C, SPI and
// flash engines and the PLL access are not modelled. The check needs no more: both sides run this model.
module EFB(input WBCLKI, WBRSTI, WBCYCI, WBSTBI, WBWEI, WBADRI0, WBADRI1, WBADRI2, WBADRI3, WBADRI4, WBADRI5, WBADRI6, WBADRI7, WBDATI0, WBDATI1, WBDATI2, WBDATI3, WBDATI4, WBDATI5, WBDATI6, WBDATI7, PLL0DATI0, PLL0DATI1, PLL0DATI2, PLL0DATI3, PLL0DATI4, PLL0DATI5, PLL0DATI6, PLL0DATI7, PLL0ACKI, PLL1DATI0, PLL1DATI1, PLL1DATI2, PLL1DATI3, PLL1DATI4, PLL1DATI5, PLL1DATI6, PLL1DATI7, PLL1ACKI, I2C1SCLI, I2C1SDAI, I2C2SCLI, I2C2SDAI, SPISCKI, SPIMISOI, SPIMOSII, SPISCSN, TCCLKI, TCRSTN, TCIC, UFMSN,
	output WBDATO0, WBDATO1, WBDATO2, WBDATO3, WBDATO4, WBDATO5, WBDATO6, WBDATO7, WBACKO, PLLCLKO, PLLRSTO, PLL0STBO, PLL1STBO, PLLWEO, PLLADRO0, PLLADRO1, PLLADRO2, PLLADRO3, PLLADRO4, PLLDATO0, PLLDATO1, PLLDATO2, PLLDATO3, PLLDATO4, PLLDATO5, PLLDATO6, PLLDATO7, I2C1SCLO, I2C1SCLOEN, I2C1SDAO, I2C1SDAOEN, I2C2SCLO, I2C2SCLOEN, I2C2SDAO, I2C2SDAOEN, I2C1IRQO, I2C2IRQO, SPISCKO, SPISCKEN, SPIMISOO, SPIMISOEN, SPIMOSIO, SPIMOSIEN, SPIMCSN0, SPIMCSN1, SPIMCSN2, SPIMCSN3, SPIMCSN4, SPIMCSN5, SPIMCSN6, SPIMCSN7, SPICSNEN, SPIIRQO, TCINT, TCOC, WBCUFMIRQ, CFGWAKE, CFGSTDBY);
	parameter EFB_I2C1 = "DISABLED";
	parameter EFB_I2C2 = "DISABLED";
	parameter EFB_SPI = "DISABLED";
	parameter EFB_TC = "DISABLED";
	parameter EFB_TC_PORTMODE = "NO_WB";
	parameter EFB_UFM = "DISABLED";
	parameter EFB_WB_CLK_FREQ = "50.0";
	parameter DEV_DENSITY = "1200L";
	parameter GSR = "ENABLED";
	parameter I2C1_ADDRESSING = "7BIT";
	parameter I2C1_SLAVE_ADDR = "0b1000001";
	parameter I2C1_BUS_PERF = "100kHz";
	parameter I2C1_CLK_DIVIDER = 1;
	parameter I2C1_GEN_CALL = "DISABLED";
	parameter I2C1_WAKEUP = "DISABLED";
	parameter I2C2_ADDRESSING = "7BIT";
	parameter I2C2_SLAVE_ADDR = "0b1000010";
	parameter I2C2_BUS_PERF = "100kHz";
	parameter I2C2_CLK_DIVIDER = 1;
	parameter I2C2_GEN_CALL = "DISABLED";
	parameter I2C2_WAKEUP = "DISABLED";
	parameter SPI_MODE = "SLAVE";
	parameter _SPIMCSN = 0;	// the master's chip selects in use, from the decompiled bitstream's register image (tools/machxo_efb.py); not modelled
	parameter SPI_CLK_DIVIDER = 1;
	parameter SPI_LSB_FIRST = "DISABLED";
	parameter SPI_CLK_INV = "DISABLED";
	parameter SPI_PHASE_ADJ = "DISABLED";
	parameter SPI_SLAVE_HANDSHAKE = "DISABLED";
	parameter SPI_INTR_TXRDY = "DISABLED";
	parameter SPI_INTR_RXRDY = "DISABLED";
	parameter SPI_INTR_TXOVR = "DISABLED";
	parameter SPI_INTR_RXOVR = "DISABLED";
	parameter SPI_WAKEUP = "DISABLED";
	parameter TC_MODE = "CTCM";
	parameter TC_SCLK_SEL = "PCLOCK";
	parameter TC_CCLK_SEL = 1;
	parameter TC_TOP_SET = 65535;
	parameter TC_OCR_SET = 32767;
	parameter TC_OC_MODE = "TOGGLE";
	parameter TC_RESETN = "ENABLED";
	parameter TC_TOP_SEL = "ON";
	parameter TC_OV_INT = "OFF";
	parameter TC_OCR_INT = "OFF";
	parameter TC_ICR_INT = "OFF";
	parameter TC_OVERFLOW = "DISABLED";
	parameter TC_ICAPTURE = "DISABLED";
	parameter UFM_INIT_PAGES = 0;
	parameter UFM_INIT_START_PAGE = 0;
	parameter UFM_INIT_ALL_ZEROS = "ENABLED";
	parameter UFM_INIT_FILE_NAME = "NONE";
	parameter UFM_INIT_FILE_FORMAT = "HEX";
	reg [7:0] r [0:255];
	integer i;
	function [2:0] cclk(input integer v); cclk = v == 1 ? 1 : v == 8 ? 2 : v == 64 ? 3 : v == 256 ? 4 : v == 1024 ? 5 : 0; endfunction
	initial begin
		for (i = 0; i < 256; i = i + 1) r[i] = 0;
		if (EFB_I2C1 == "ENABLED") begin
			r[8'h40] = 8'h80 | (I2C1_GEN_CALL == "ENABLED" ? 8'h40 : 0) | (I2C1_WAKEUP == "ENABLED" ? 8'h20 : 0); r[8'h41] = 8'h04;
			r[8'h42] = (I2C1_CLK_DIVIDER - 1) & 255; r[8'h43] = ((I2C1_CLK_DIVIDER - 1) >> 8) & 3;
		end
		if (EFB_I2C2 == "ENABLED") begin
			r[8'h4A] = 8'h80 | (I2C2_GEN_CALL == "ENABLED" ? 8'h40 : 0) | (I2C2_WAKEUP == "ENABLED" ? 8'h20 : 0); r[8'h4B] = 8'h04;
			r[8'h4C] = (I2C2_CLK_DIVIDER - 1) & 255; r[8'h4D] = ((I2C2_CLK_DIVIDER - 1) >> 8) & 3;
		end
		if (EFB_SPI == "ENABLED") begin
			r[8'h55] = 8'h80 | (SPI_WAKEUP == "ENABLED" ? 8'h40 : 0);
			r[8'h56] = (SPI_LSB_FIRST == "ENABLED" ? 1 : 0) | (SPI_PHASE_ADJ == "ENABLED" ? 2 : 0) | (SPI_CLK_INV == "ENABLED" ? 4 : 0)
				| (SPI_SLAVE_HANDSHAKE == "ENABLED" ? 8'h28 : 0);
			r[8'h57] = SPI_CLK_DIVIDER - 1; r[8'h58] = 8'hFF;
			r[8'h5D] = (SPI_INTR_TXRDY == "ENABLED" ? 8'h10 : 0) | (SPI_INTR_RXRDY == "ENABLED" ? 8'h08 : 0)
				| (SPI_INTR_TXOVR == "ENABLED" ? 8'h04 : 0) | (SPI_INTR_RXOVR == "ENABLED" ? 8'h02 : 0);
		end
		if (EFB_TC == "ENABLED") begin
			r[8'h5E] = {GSR == "DISABLED" ? 2'b11 : 2'b00, cclk(TC_CCLK_SEL), 3'b000};
			r[8'h5F] = 8'h40 | (TC_ICAPTURE == "ENABLED" ? 8'h20 : 0) | (TC_TOP_SEL == "ON" ? 8'h10 : 0) | ((TC_OC_MODE == "WAVE_GENERATOR" ? 2 : 1) << 2)
				| (TC_MODE == "WATCHDOG" ? 0 : TC_MODE == "CTCM" ? 1 : TC_MODE == "FASTPWM" ? 2 : 3);
			r[8'h60] = TC_TOP_SET & 255; r[8'h61] = (TC_TOP_SET >> 8) & 255; r[8'h62] = TC_OCR_SET & 255; r[8'h63] = (TC_OCR_SET >> 8) & 255;
			r[8'h6F] = (TC_OV_INT == "ON" ? 1 : 0) | (TC_OCR_INT == "ON" ? 2 : 0) | (TC_ICR_INT == "ON" ? 4 : 0);
		end
	end
	// Wishbone: WBACKO one cycle after a strobe; writes on WBWEI; the timer flags (0x6E) clear by writing 1
	wire [7:0] adr = {WBADRI7, WBADRI6, WBADRI5, WBADRI4, WBADRI3, WBADRI2, WBADRI1, WBADRI0};
	wire [7:0] di = {WBDATI7, WBDATI6, WBDATI5, WBDATI4, WBDATI3, WBDATI2, WBDATI1, WBDATI0};
	reg ack = 0; reg [7:0] dout = 0;
	wire [15:0] top = {r[8'h61], r[8'h60]}, ocr = {r[8'h63], r[8'h62]};
	reg [15:0] cnt = 0; reg up = 1; reg [9:0] pre = 0; reg oc = 0, ic0 = 0; reg [2:0] flg = 0; reg [2:0] clr = 0;
	always @(posedge WBCLKI) begin
		ack <= WBRSTI === 1'b1 ? 1'b0 : WBCYCI === 1'b1 && WBSTBI === 1'b1 && !ack;
		clr <= 0;
		if (WBRSTI !== 1'b1 && WBCYCI === 1'b1 && WBSTBI === 1'b1 && !ack) begin
			if (WBWEI === 1'b1) begin
				if (adr == 8'h6E) clr <= di[2:0];
				else r[adr] <= di;
			end
			dout <= adr == 8'h65 ? cnt[7:0] : adr == 8'h66 ? cnt[15:8] : adr == 8'h6E ? {5'b0, flg} : r[adr];
		end
	end
	assign {WBDATO7, WBDATO6, WBDATO5, WBDATO4, WBDATO3, WBDATO2, WBDATO1, WBDATO0} = dout;
	assign WBACKO = ack;
	// timer / counter on TCCLKI, prescaled; mode from 0x5F bits 1:0 (0 watchdog, 1 clear on TOP, 2 fast PWM, 3 phase and frequency correct
	// PWM), compare output mode bits 3:2 (1 toggle on match, 2 waveform), TOP from 0x60 unless bit 4 is clear (then 0xFFFF), capture bit 5
	wire [1:0] mode = r[8'h5F][1:0];
	wire [15:0] tmax = r[8'h5F][4] ? top : 16'hFFFF;
	wire [9:0] div = r[8'h5E][5:3] == 2 ? 7 : r[8'h5E][5:3] == 3 ? 63 : r[8'h5E][5:3] == 4 ? 255 : r[8'h5E][5:3] == 5 ? 1023 : 0;
	wire [15:0] nxt = mode == 3 ? (up ? cnt + 1 : cnt - 1) : cnt == tmax ? 16'd0 : cnt + 1;
	always @(posedge TCCLKI or negedge TCRSTN)
		if (TCRSTN === 1'b0) begin cnt <= 0; up <= 1; pre <= 0; oc <= 0; ic0 <= 0; flg <= 0; end
		else if (EFB_TC == "ENABLED") begin
			flg <= flg & ~clr;
			ic0 <= TCIC;
			if (r[8'h5F][5] && TCIC === 1'b1 && ic0 === 1'b0) begin r[8'h6B] <= cnt[7:0]; r[8'h6C] <= cnt[15:8]; flg[2] <= 1; end
			pre <= pre == div ? 10'd0 : pre + 1;
			if (pre == div) begin
				cnt <= nxt;
				if (mode == 3) begin
					if (up && nxt == tmax) up <= 0;
					if (!up && nxt == 0) begin up <= 1; flg[0] <= 1; end
				end else if (cnt == tmax) flg[0] <= 1;
				if (cnt == ocr) flg[1] <= 1;
				if (mode >= 2 || r[8'h5F][3:2] == 2) oc <= nxt < ocr;
				else if (cnt == ocr && r[8'h5F][3:2] == 1) oc <= ~oc;
			end
		end
	assign TCOC = oc;
	assign TCINT = |(flg & r[8'h6F][2:0]);
	// not modelled, at rest: pins released, chip selects high, interrupts and the PLL port low
	assign {I2C1SCLO, I2C1SDAO, I2C2SCLO, I2C2SDAO, SPISCKO, SPIMISOO, SPIMOSIO} = 0;
	assign {I2C1SCLOEN, I2C1SDAOEN, I2C2SCLOEN, I2C2SDAOEN, SPISCKEN, SPIMISOEN, SPIMOSIEN, SPICSNEN} = 8'hFF;
	assign {SPIMCSN7, SPIMCSN6, SPIMCSN5, SPIMCSN4, SPIMCSN3, SPIMCSN2, SPIMCSN1, SPIMCSN0} = 8'hFF;
	assign {I2C1IRQO, I2C2IRQO, SPIIRQO, WBCUFMIRQ, CFGWAKE, CFGSTDBY, PLLCLKO, PLLRSTO, PLL0STBO, PLL1STBO, PLLWEO} = 0;
	assign {PLLADRO4, PLLADRO3, PLLADRO2, PLLADRO1, PLLADRO0} = 0;
	assign {PLLDATO7, PLLDATO6, PLLDATO5, PLLDATO4, PLLDATO3, PLLDATO2, PLLDATO1, PLLDATO0} = 0;
endmodule

// EFBB (MachXO3D): the EFB with the tamper detection pins, which rest
module EFBB(input WBCLKI, WBRSTI, WBCYCI, WBSTBI, WBWEI, WBADRI0, WBADRI1, WBADRI2, WBADRI3, WBADRI4, WBADRI5, WBADRI6, WBADRI7, WBDATI0, WBDATI1, WBDATI2, WBDATI3, WBDATI4, WBDATI5, WBDATI6, WBDATI7, PLL0DATI0, PLL0DATI1, PLL0DATI2, PLL0DATI3, PLL0DATI4, PLL0DATI5, PLL0DATI6, PLL0DATI7, PLL0ACKI, PLL1DATI0, PLL1DATI1, PLL1DATI2, PLL1DATI3, PLL1DATI4, PLL1DATI5, PLL1DATI6, PLL1DATI7, PLL1ACKI, I2C1SCLI, I2C1SDAI, I2C2SCLI, I2C2SDAI, SPISCKI, SPIMISOI, SPIMOSII, SPISCSN, TCCLKI, TCRSTN, TCIC, UFMSN,
	output WBDATO0, WBDATO1, WBDATO2, WBDATO3, WBDATO4, WBDATO5, WBDATO6, WBDATO7, WBACKO, PLLCLKO, PLLRSTO, PLL0STBO, PLL1STBO, PLLWEO, PLLADRO0, PLLADRO1, PLLADRO2, PLLADRO3, PLLADRO4, PLLDATO0, PLLDATO1, PLLDATO2, PLLDATO3, PLLDATO4, PLLDATO5, PLLDATO6, PLLDATO7, I2C1SCLO, I2C1SCLOEN, I2C1SDAO, I2C1SDAOEN, I2C2SCLO, I2C2SCLOEN, I2C2SDAO, I2C2SDAOEN, I2C1IRQO, I2C2IRQO, SPISCKO, SPISCKEN, SPIMISOO, SPIMISOEN, SPIMOSIO, SPIMOSIEN, SPIMCSN0, SPIMCSN1, SPIMCSN2, SPIMCSN3, SPIMCSN4, SPIMCSN5, SPIMCSN6, SPIMCSN7, SPICSNEN, SPIIRQO, TCINT, TCOC, WBCUFMIRQ, CFGWAKE, CFGSTDBY,
	input TAMPERDETEN, TAMPERLOCKSRC, TAMPERDETCLK,
	output TAMPERDET, TAMPERTYPE0, TAMPERTYPE1, TAMPERSRC0, TAMPERSRC1);
	parameter EFB_I2C1 = "DISABLED";
	parameter EFB_I2C2 = "DISABLED";
	parameter EFB_SPI = "DISABLED";
	parameter EFB_TC = "DISABLED";
	parameter EFB_TC_PORTMODE = "NO_WB";
	parameter EFB_UFM = "DISABLED";
	parameter EFB_WB_CLK_FREQ = "50.0";
	parameter DEV_DENSITY = "1200L";
	parameter GSR = "ENABLED";
	parameter I2C1_ADDRESSING = "7BIT";
	parameter I2C1_SLAVE_ADDR = "0b1000001";
	parameter I2C1_BUS_PERF = "100kHz";
	parameter I2C1_CLK_DIVIDER = 1;
	parameter I2C1_GEN_CALL = "DISABLED";
	parameter I2C1_WAKEUP = "DISABLED";
	parameter I2C2_ADDRESSING = "7BIT";
	parameter I2C2_SLAVE_ADDR = "0b1000010";
	parameter I2C2_BUS_PERF = "100kHz";
	parameter I2C2_CLK_DIVIDER = 1;
	parameter I2C2_GEN_CALL = "DISABLED";
	parameter I2C2_WAKEUP = "DISABLED";
	parameter SPI_MODE = "SLAVE";
	parameter _SPIMCSN = 0;	// the master's chip selects in use, from the decompiled bitstream's register image (tools/machxo_efb.py); not modelled
	parameter SPI_CLK_DIVIDER = 1;
	parameter SPI_LSB_FIRST = "DISABLED";
	parameter SPI_CLK_INV = "DISABLED";
	parameter SPI_PHASE_ADJ = "DISABLED";
	parameter SPI_SLAVE_HANDSHAKE = "DISABLED";
	parameter SPI_INTR_TXRDY = "DISABLED";
	parameter SPI_INTR_RXRDY = "DISABLED";
	parameter SPI_INTR_TXOVR = "DISABLED";
	parameter SPI_INTR_RXOVR = "DISABLED";
	parameter SPI_WAKEUP = "DISABLED";
	parameter TC_MODE = "CTCM";
	parameter TC_SCLK_SEL = "PCLOCK";
	parameter TC_CCLK_SEL = 1;
	parameter TC_TOP_SET = 65535;
	parameter TC_OCR_SET = 32767;
	parameter TC_OC_MODE = "TOGGLE";
	parameter TC_RESETN = "ENABLED";
	parameter TC_TOP_SEL = "ON";
	parameter TC_OV_INT = "OFF";
	parameter TC_OCR_INT = "OFF";
	parameter TC_ICR_INT = "OFF";
	parameter TC_OVERFLOW = "DISABLED";
	parameter TC_ICAPTURE = "DISABLED";
	parameter UFM_INIT_PAGES = 0;
	parameter UFM_INIT_START_PAGE = 0;
	parameter UFM_INIT_ALL_ZEROS = "ENABLED";
	parameter UFM_INIT_FILE_NAME = "NONE";
	parameter UFM_INIT_FILE_FORMAT = "HEX";
	EFB #(.EFB_I2C1(EFB_I2C1), .EFB_I2C2(EFB_I2C2), .EFB_SPI(EFB_SPI), .EFB_TC(EFB_TC), .EFB_TC_PORTMODE(EFB_TC_PORTMODE), .EFB_UFM(EFB_UFM), .EFB_WB_CLK_FREQ(EFB_WB_CLK_FREQ), .DEV_DENSITY(DEV_DENSITY), .GSR(GSR), .I2C1_ADDRESSING(I2C1_ADDRESSING), .I2C1_SLAVE_ADDR(I2C1_SLAVE_ADDR), .I2C1_BUS_PERF(I2C1_BUS_PERF), .I2C1_CLK_DIVIDER(I2C1_CLK_DIVIDER), .I2C1_GEN_CALL(I2C1_GEN_CALL), .I2C1_WAKEUP(I2C1_WAKEUP), .I2C2_ADDRESSING(I2C2_ADDRESSING), .I2C2_SLAVE_ADDR(I2C2_SLAVE_ADDR), .I2C2_BUS_PERF(I2C2_BUS_PERF), .I2C2_CLK_DIVIDER(I2C2_CLK_DIVIDER), .I2C2_GEN_CALL(I2C2_GEN_CALL), .I2C2_WAKEUP(I2C2_WAKEUP), .SPI_MODE(SPI_MODE), .SPI_CLK_DIVIDER(SPI_CLK_DIVIDER), .SPI_LSB_FIRST(SPI_LSB_FIRST), .SPI_CLK_INV(SPI_CLK_INV), .SPI_PHASE_ADJ(SPI_PHASE_ADJ), .SPI_SLAVE_HANDSHAKE(SPI_SLAVE_HANDSHAKE), .SPI_INTR_TXRDY(SPI_INTR_TXRDY), .SPI_INTR_RXRDY(SPI_INTR_RXRDY), .SPI_INTR_TXOVR(SPI_INTR_TXOVR), .SPI_INTR_RXOVR(SPI_INTR_RXOVR), .SPI_WAKEUP(SPI_WAKEUP), .TC_MODE(TC_MODE), .TC_SCLK_SEL(TC_SCLK_SEL), .TC_CCLK_SEL(TC_CCLK_SEL), .TC_TOP_SET(TC_TOP_SET), .TC_OCR_SET(TC_OCR_SET), .TC_OC_MODE(TC_OC_MODE), .TC_RESETN(TC_RESETN), .TC_TOP_SEL(TC_TOP_SEL), .TC_OV_INT(TC_OV_INT), .TC_OCR_INT(TC_OCR_INT), .TC_ICR_INT(TC_ICR_INT), .TC_OVERFLOW(TC_OVERFLOW), .TC_ICAPTURE(TC_ICAPTURE), .UFM_INIT_PAGES(UFM_INIT_PAGES), .UFM_INIT_START_PAGE(UFM_INIT_START_PAGE), .UFM_INIT_ALL_ZEROS(UFM_INIT_ALL_ZEROS), .UFM_INIT_FILE_NAME(UFM_INIT_FILE_NAME), .UFM_INIT_FILE_FORMAT(UFM_INIT_FILE_FORMAT)) e (.WBCLKI(WBCLKI), .WBRSTI(WBRSTI), .WBCYCI(WBCYCI), .WBSTBI(WBSTBI), .WBWEI(WBWEI), .WBADRI0(WBADRI0), .WBADRI1(WBADRI1), .WBADRI2(WBADRI2), .WBADRI3(WBADRI3), .WBADRI4(WBADRI4), .WBADRI5(WBADRI5), .WBADRI6(WBADRI6), .WBADRI7(WBADRI7), .WBDATI0(WBDATI0), .WBDATI1(WBDATI1), .WBDATI2(WBDATI2), .WBDATI3(WBDATI3), .WBDATI4(WBDATI4), .WBDATI5(WBDATI5), .WBDATI6(WBDATI6), .WBDATI7(WBDATI7), .PLL0DATI0(PLL0DATI0), .PLL0DATI1(PLL0DATI1), .PLL0DATI2(PLL0DATI2), .PLL0DATI3(PLL0DATI3), .PLL0DATI4(PLL0DATI4), .PLL0DATI5(PLL0DATI5), .PLL0DATI6(PLL0DATI6), .PLL0DATI7(PLL0DATI7), .PLL0ACKI(PLL0ACKI), .PLL1DATI0(PLL1DATI0), .PLL1DATI1(PLL1DATI1), .PLL1DATI2(PLL1DATI2), .PLL1DATI3(PLL1DATI3), .PLL1DATI4(PLL1DATI4), .PLL1DATI5(PLL1DATI5), .PLL1DATI6(PLL1DATI6), .PLL1DATI7(PLL1DATI7), .PLL1ACKI(PLL1ACKI), .I2C1SCLI(I2C1SCLI), .I2C1SDAI(I2C1SDAI), .I2C2SCLI(I2C2SCLI), .I2C2SDAI(I2C2SDAI), .SPISCKI(SPISCKI), .SPIMISOI(SPIMISOI), .SPIMOSII(SPIMOSII), .SPISCSN(SPISCSN), .TCCLKI(TCCLKI), .TCRSTN(TCRSTN), .TCIC(TCIC), .UFMSN(UFMSN), .WBDATO0(WBDATO0), .WBDATO1(WBDATO1), .WBDATO2(WBDATO2), .WBDATO3(WBDATO3), .WBDATO4(WBDATO4), .WBDATO5(WBDATO5), .WBDATO6(WBDATO6), .WBDATO7(WBDATO7), .WBACKO(WBACKO), .PLLCLKO(PLLCLKO), .PLLRSTO(PLLRSTO), .PLL0STBO(PLL0STBO), .PLL1STBO(PLL1STBO), .PLLWEO(PLLWEO), .PLLADRO0(PLLADRO0), .PLLADRO1(PLLADRO1), .PLLADRO2(PLLADRO2), .PLLADRO3(PLLADRO3), .PLLADRO4(PLLADRO4), .PLLDATO0(PLLDATO0), .PLLDATO1(PLLDATO1), .PLLDATO2(PLLDATO2), .PLLDATO3(PLLDATO3), .PLLDATO4(PLLDATO4), .PLLDATO5(PLLDATO5), .PLLDATO6(PLLDATO6), .PLLDATO7(PLLDATO7), .I2C1SCLO(I2C1SCLO), .I2C1SCLOEN(I2C1SCLOEN), .I2C1SDAO(I2C1SDAO), .I2C1SDAOEN(I2C1SDAOEN), .I2C2SCLO(I2C2SCLO), .I2C2SCLOEN(I2C2SCLOEN), .I2C2SDAO(I2C2SDAO), .I2C2SDAOEN(I2C2SDAOEN), .I2C1IRQO(I2C1IRQO), .I2C2IRQO(I2C2IRQO), .SPISCKO(SPISCKO), .SPISCKEN(SPISCKEN), .SPIMISOO(SPIMISOO), .SPIMISOEN(SPIMISOEN), .SPIMOSIO(SPIMOSIO), .SPIMOSIEN(SPIMOSIEN), .SPIMCSN0(SPIMCSN0), .SPIMCSN1(SPIMCSN1), .SPIMCSN2(SPIMCSN2), .SPIMCSN3(SPIMCSN3), .SPIMCSN4(SPIMCSN4), .SPIMCSN5(SPIMCSN5), .SPIMCSN6(SPIMCSN6), .SPIMCSN7(SPIMCSN7), .SPICSNEN(SPICSNEN), .SPIIRQO(SPIIRQO), .TCINT(TCINT), .TCOC(TCOC), .WBCUFMIRQ(WBCUFMIRQ), .CFGWAKE(CFGWAKE), .CFGSTDBY(CFGSTDBY));
	assign {TAMPERDET, TAMPERTYPE0, TAMPERTYPE1, TAMPERSRC0, TAMPERSRC1} = 0;
endmodule

// Block RAM primitives instantiated in a design (the RTL side of scripts/check_machxo.sh): tools/machxo_ebr_sim.v's MACHXO_EBR, the
// model the decompiled bitstream uses, on the primitive's pins as nextpnr's packer puts them on the block (machxo2/pack.cc: DP8KC pin
// for pin; SP8KC on port A; PDPW8KC writes DI[8:0] / DI[17:9] on DIA / DIB, byte enables on ADA1-0, ADW on ADA12-4, reads on port B,
// DO[8:0] on DOB, DO[17:9] on DOA), so the check compares the routing and settings of a bitstream with the primitive's. Unconnected
// inputs read 0 (the model's pull-downs). Contents from INITVAL_00..1F.
module DP8KC(input DIA0, DIA1, DIA2, DIA3, DIA4, DIA5, DIA6, DIA7, DIA8, ADA0, ADA1, ADA2, ADA3, ADA4, ADA5, ADA6, ADA7, ADA8, ADA9, ADA10, ADA11, ADA12, CEA, OCEA, CLKA, WEA, CSA0, CSA1, CSA2, RSTA,
	input DIB0, DIB1, DIB2, DIB3, DIB4, DIB5, DIB6, DIB7, DIB8, ADB0, ADB1, ADB2, ADB3, ADB4, ADB5, ADB6, ADB7, ADB8, ADB9, ADB10, ADB11, ADB12, CEB, OCEB, CLKB, WEB, CSB0, CSB1, CSB2, RSTB,
	output DOA0, DOA1, DOA2, DOA3, DOA4, DOA5, DOA6, DOA7, DOA8, DOB0, DOB1, DOB2, DOB3, DOB4, DOB5, DOB6, DOB7, DOB8);
	parameter DATA_WIDTH_A = 9, DATA_WIDTH_B = 9, REGMODE_A = "NOREG", REGMODE_B = "NOREG", CSDECODE_A = "0b000", CSDECODE_B = "0b000";
	parameter WRITEMODE_A = "NORMAL", WRITEMODE_B = "NORMAL", GSR = "ENABLED", RESETMODE = "SYNC", ASYNC_RESET_RELEASE = "SYNC", INIT_DATA = "STATIC";
	parameter INITVAL_00 = "0x00", INITVAL_01 = "0x00", INITVAL_02 = "0x00", INITVAL_03 = "0x00", INITVAL_04 = "0x00", INITVAL_05 = "0x00", INITVAL_06 = "0x00", INITVAL_07 = "0x00",
		INITVAL_08 = "0x00", INITVAL_09 = "0x00", INITVAL_0A = "0x00", INITVAL_0B = "0x00", INITVAL_0C = "0x00", INITVAL_0D = "0x00", INITVAL_0E = "0x00", INITVAL_0F = "0x00",
		INITVAL_10 = "0x00", INITVAL_11 = "0x00", INITVAL_12 = "0x00", INITVAL_13 = "0x00", INITVAL_14 = "0x00", INITVAL_15 = "0x00", INITVAL_16 = "0x00", INITVAL_17 = "0x00",
		INITVAL_18 = "0x00", INITVAL_19 = "0x00", INITVAL_1A = "0x00", INITVAL_1B = "0x00", INITVAL_1C = "0x00", INITVAL_1D = "0x00", INITVAL_1E = "0x00", INITVAL_1F = "0x00";
	localparam [15:0] WA = DATA_WIDTH_A == 18 || DATA_WIDTH_A == "18" ? "18" : DATA_WIDTH_A == 9 || DATA_WIDTH_A == "9" ? "9" : DATA_WIDTH_A == 4 || DATA_WIDTH_A == "4" ? "4" : DATA_WIDTH_A == 2 || DATA_WIDTH_A == "2" ? "2" : "1";
	localparam [15:0] WB = DATA_WIDTH_B == 18 || DATA_WIDTH_B == "18" ? "18" : DATA_WIDTH_B == 9 || DATA_WIDTH_B == "9" ? "9" : DATA_WIDTH_B == 4 || DATA_WIDTH_B == "4" ? "4" : DATA_WIDTH_B == 2 || DATA_WIDTH_B == "2" ? "2" : "1";
	// Yosys emits the x18 write port on DP8KC pins. The packer selects
	// PDPW8KC, with byte enables on ADA[1:0] and the read width on B.
	MACHXO_EBR #(.MODE(WA == "18" ? "PDPW8KC" : "DP8KC"), .DATA_WIDTH_R(WB),
		.DATA_WIDTH_A(WA), .DATA_WIDTH_B(WB), .WRITEMODE_A(WRITEMODE_A), .WRITEMODE_B(WRITEMODE_B),
		.REGMODE_A(REGMODE_A), .REGMODE_B(REGMODE_B), .RESETMODE(RESETMODE), .CSDECODE_A(CSDECODE_A), .CSDECODE_B(CSDECODE_B), .INITVAL_00(INITVAL_00), .INITVAL_01(INITVAL_01), .INITVAL_02(INITVAL_02), .INITVAL_03(INITVAL_03), .INITVAL_04(INITVAL_04), .INITVAL_05(INITVAL_05), .INITVAL_06(INITVAL_06), .INITVAL_07(INITVAL_07), .INITVAL_08(INITVAL_08), .INITVAL_09(INITVAL_09), .INITVAL_0A(INITVAL_0A), .INITVAL_0B(INITVAL_0B), .INITVAL_0C(INITVAL_0C), .INITVAL_0D(INITVAL_0D), .INITVAL_0E(INITVAL_0E), .INITVAL_0F(INITVAL_0F), .INITVAL_10(INITVAL_10), .INITVAL_11(INITVAL_11), .INITVAL_12(INITVAL_12), .INITVAL_13(INITVAL_13), .INITVAL_14(INITVAL_14), .INITVAL_15(INITVAL_15), .INITVAL_16(INITVAL_16), .INITVAL_17(INITVAL_17), .INITVAL_18(INITVAL_18), .INITVAL_19(INITVAL_19), .INITVAL_1A(INITVAL_1A), .INITVAL_1B(INITVAL_1B), .INITVAL_1C(INITVAL_1C), .INITVAL_1D(INITVAL_1D), .INITVAL_1E(INITVAL_1E), .INITVAL_1F(INITVAL_1F)) e (
		.DIA0(DIA0), .DIA1(DIA1), .DIA2(DIA2), .DIA3(DIA3), .DIA4(DIA4), .DIA5(DIA5), .DIA6(DIA6), .DIA7(DIA7), .DIA8(DIA8), .DIB0(DIB0), .DIB1(DIB1), .DIB2(DIB2), .DIB3(DIB3), .DIB4(DIB4), .DIB5(DIB5), .DIB6(DIB6), .DIB7(DIB7), .DIB8(DIB8), .ADA0(ADA0), .ADA1(ADA1), .ADA2(ADA2), .ADA3(ADA3), .ADA4(ADA4), .ADA5(ADA5), .ADA6(ADA6), .ADA7(ADA7), .ADA8(ADA8), .ADA9(ADA9), .ADA10(ADA10), .ADA11(ADA11), .ADA12(ADA12), .ADB0(ADB0), .ADB1(ADB1), .ADB2(ADB2), .ADB3(ADB3), .ADB4(ADB4), .ADB5(ADB5), .ADB6(ADB6), .ADB7(ADB7), .ADB8(ADB8), .ADB9(ADB9), .ADB10(ADB10), .ADB11(ADB11), .ADB12(ADB12),
		.CEA(CEA), .OCEA(OCEA), .CLKA(CLKA), .WEA(WEA), .RSTA(RSTA), .CSA0(CSA0), .CSA1(CSA1), .CSA2(CSA2),
		.CEB(CEB), .OCEB(OCEB), .CLKB(CLKB), .WEB(WEB), .RSTB(RSTB), .CSB0(CSB0), .CSB1(CSB1), .CSB2(CSB2),
		.DOA0(DOA0), .DOA1(DOA1), .DOA2(DOA2), .DOA3(DOA3), .DOA4(DOA4), .DOA5(DOA5), .DOA6(DOA6), .DOA7(DOA7), .DOA8(DOA8), .DOB0(DOB0), .DOB1(DOB1), .DOB2(DOB2), .DOB3(DOB3), .DOB4(DOB4), .DOB5(DOB5), .DOB6(DOB6), .DOB7(DOB7), .DOB8(DOB8));
endmodule

module SP8KC(input DI0, DI1, DI2, DI3, DI4, DI5, DI6, DI7, DI8, AD0, AD1, AD2, AD3, AD4, AD5, AD6, AD7, AD8, AD9, AD10, AD11, AD12, CE, OCE, CLK, WE, CS0, CS1, CS2, RST, output DO0, DO1, DO2, DO3, DO4, DO5, DO6, DO7, DO8);
	parameter DATA_WIDTH = 9, REGMODE = "NOREG", CSDECODE = "0b000", WRITEMODE = "NORMAL", GSR = "ENABLED", RESETMODE = "SYNC";
	parameter ASYNC_RESET_RELEASE = "SYNC", INIT_DATA = "STATIC";
	parameter INITVAL_00 = "0x00", INITVAL_01 = "0x00", INITVAL_02 = "0x00", INITVAL_03 = "0x00", INITVAL_04 = "0x00", INITVAL_05 = "0x00", INITVAL_06 = "0x00", INITVAL_07 = "0x00",
		INITVAL_08 = "0x00", INITVAL_09 = "0x00", INITVAL_0A = "0x00", INITVAL_0B = "0x00", INITVAL_0C = "0x00", INITVAL_0D = "0x00", INITVAL_0E = "0x00", INITVAL_0F = "0x00",
		INITVAL_10 = "0x00", INITVAL_11 = "0x00", INITVAL_12 = "0x00", INITVAL_13 = "0x00", INITVAL_14 = "0x00", INITVAL_15 = "0x00", INITVAL_16 = "0x00", INITVAL_17 = "0x00",
		INITVAL_18 = "0x00", INITVAL_19 = "0x00", INITVAL_1A = "0x00", INITVAL_1B = "0x00", INITVAL_1C = "0x00", INITVAL_1D = "0x00", INITVAL_1E = "0x00", INITVAL_1F = "0x00";
	localparam [15:0] WA = DATA_WIDTH == 18 || DATA_WIDTH == "18" ? "18" : DATA_WIDTH == 9 || DATA_WIDTH == "9" ? "9" : DATA_WIDTH == 4 || DATA_WIDTH == "4" ? "4" : DATA_WIDTH == 2 || DATA_WIDTH == "2" ? "2" : "1";
	MACHXO_EBR #(.MODE("DP8KC"), .DATA_WIDTH_A(WA), .DATA_WIDTH_B("9"), .WRITEMODE_A(WRITEMODE), .REGMODE_A(REGMODE), .RESETMODE(RESETMODE),
		.CSDECODE_A(CSDECODE), .INITVAL_00(INITVAL_00), .INITVAL_01(INITVAL_01), .INITVAL_02(INITVAL_02), .INITVAL_03(INITVAL_03), .INITVAL_04(INITVAL_04), .INITVAL_05(INITVAL_05), .INITVAL_06(INITVAL_06), .INITVAL_07(INITVAL_07), .INITVAL_08(INITVAL_08), .INITVAL_09(INITVAL_09), .INITVAL_0A(INITVAL_0A), .INITVAL_0B(INITVAL_0B), .INITVAL_0C(INITVAL_0C), .INITVAL_0D(INITVAL_0D), .INITVAL_0E(INITVAL_0E), .INITVAL_0F(INITVAL_0F), .INITVAL_10(INITVAL_10), .INITVAL_11(INITVAL_11), .INITVAL_12(INITVAL_12), .INITVAL_13(INITVAL_13), .INITVAL_14(INITVAL_14), .INITVAL_15(INITVAL_15), .INITVAL_16(INITVAL_16), .INITVAL_17(INITVAL_17), .INITVAL_18(INITVAL_18), .INITVAL_19(INITVAL_19), .INITVAL_1A(INITVAL_1A), .INITVAL_1B(INITVAL_1B), .INITVAL_1C(INITVAL_1C), .INITVAL_1D(INITVAL_1D), .INITVAL_1E(INITVAL_1E), .INITVAL_1F(INITVAL_1F)) e (
		.DIA0(DI0), .DIA1(DI1), .DIA2(DI2), .DIA3(DI3), .DIA4(DI4), .DIA5(DI5), .DIA6(DI6), .DIA7(DI7), .DIA8(DI8),
		.ADA0(AD0), .ADA1(AD1), .ADA2(AD2), .ADA3(AD3), .ADA4(AD4), .ADA5(AD5), .ADA6(AD6), .ADA7(AD7), .ADA8(AD8), .ADA9(AD9), .ADA10(AD10), .ADA11(AD11), .ADA12(AD12),
		.CEA(CE), .OCEA(OCE), .CLKA(CLK), .WEA(WE), .RSTA(RST), .CSA0(CS0), .CSA1(CS1), .CSA2(CS2),
		.CEB(1'b0), .OCEB(1'b0), .CLKB(1'b0), .WEB(1'b0), .RSTB(1'b0), .CSB0(1'b0), .CSB1(1'b0), .CSB2(1'b0),
		.DOA0(DO0), .DOA1(DO1), .DOA2(DO2), .DOA3(DO3), .DOA4(DO4), .DOA5(DO5), .DOA6(DO6), .DOA7(DO7), .DOA8(DO8));
endmodule

module PDPW8KC(input DI0, DI1, DI2, DI3, DI4, DI5, DI6, DI7, DI8, DI9, DI10, DI11, DI12, DI13, DI14, DI15, DI16, DI17, ADW0, ADW1, ADW2, ADW3, ADW4, ADW5, ADW6, ADW7, ADW8, BE0, BE1, CEW, CLKW, CSW0, CSW1, CSW2,
	input ADR0, ADR1, ADR2, ADR3, ADR4, ADR5, ADR6, ADR7, ADR8, ADR9, ADR10, ADR11, ADR12, CER, OCER, CLKR, CSR0, CSR1, CSR2, RST, output DO0, DO1, DO2, DO3, DO4, DO5, DO6, DO7, DO8, DO9, DO10, DO11, DO12, DO13, DO14, DO15, DO16, DO17);
	parameter DATA_WIDTH_W = 18, DATA_WIDTH_R = 9, REGMODE = "NOREG", CSDECODE_W = "0b000", CSDECODE_R = "0b000", GSR = "ENABLED";
	parameter RESETMODE = "SYNC", ASYNC_RESET_RELEASE = "SYNC", INIT_DATA = "STATIC";
	parameter INITVAL_00 = "0x00", INITVAL_01 = "0x00", INITVAL_02 = "0x00", INITVAL_03 = "0x00", INITVAL_04 = "0x00", INITVAL_05 = "0x00", INITVAL_06 = "0x00", INITVAL_07 = "0x00",
		INITVAL_08 = "0x00", INITVAL_09 = "0x00", INITVAL_0A = "0x00", INITVAL_0B = "0x00", INITVAL_0C = "0x00", INITVAL_0D = "0x00", INITVAL_0E = "0x00", INITVAL_0F = "0x00",
		INITVAL_10 = "0x00", INITVAL_11 = "0x00", INITVAL_12 = "0x00", INITVAL_13 = "0x00", INITVAL_14 = "0x00", INITVAL_15 = "0x00", INITVAL_16 = "0x00", INITVAL_17 = "0x00",
		INITVAL_18 = "0x00", INITVAL_19 = "0x00", INITVAL_1A = "0x00", INITVAL_1B = "0x00", INITVAL_1C = "0x00", INITVAL_1D = "0x00", INITVAL_1E = "0x00", INITVAL_1F = "0x00";
	localparam [15:0] WR = DATA_WIDTH_R == 18 || DATA_WIDTH_R == "18" ? "18" : DATA_WIDTH_R == 9 || DATA_WIDTH_R == "9" ? "9" : DATA_WIDTH_R == 4 || DATA_WIDTH_R == "4" ? "4" : DATA_WIDTH_R == 2 || DATA_WIDTH_R == "2" ? "2" : "1";
	MACHXO_EBR #(.MODE("PDPW8KC"), .DATA_WIDTH_R(WR), .REGMODE_A(REGMODE), .REGMODE_B(REGMODE), .RESETMODE(RESETMODE),
		.CSDECODE_A(CSDECODE_W), .CSDECODE_B(CSDECODE_R), .INITVAL_00(INITVAL_00), .INITVAL_01(INITVAL_01), .INITVAL_02(INITVAL_02), .INITVAL_03(INITVAL_03), .INITVAL_04(INITVAL_04), .INITVAL_05(INITVAL_05), .INITVAL_06(INITVAL_06), .INITVAL_07(INITVAL_07), .INITVAL_08(INITVAL_08), .INITVAL_09(INITVAL_09), .INITVAL_0A(INITVAL_0A), .INITVAL_0B(INITVAL_0B), .INITVAL_0C(INITVAL_0C), .INITVAL_0D(INITVAL_0D), .INITVAL_0E(INITVAL_0E), .INITVAL_0F(INITVAL_0F), .INITVAL_10(INITVAL_10), .INITVAL_11(INITVAL_11), .INITVAL_12(INITVAL_12), .INITVAL_13(INITVAL_13), .INITVAL_14(INITVAL_14), .INITVAL_15(INITVAL_15), .INITVAL_16(INITVAL_16), .INITVAL_17(INITVAL_17), .INITVAL_18(INITVAL_18), .INITVAL_19(INITVAL_19), .INITVAL_1A(INITVAL_1A), .INITVAL_1B(INITVAL_1B), .INITVAL_1C(INITVAL_1C), .INITVAL_1D(INITVAL_1D), .INITVAL_1E(INITVAL_1E), .INITVAL_1F(INITVAL_1F)) e (
		.DIA0(DI0), .DIA1(DI1), .DIA2(DI2), .DIA3(DI3), .DIA4(DI4), .DIA5(DI5), .DIA6(DI6), .DIA7(DI7), .DIA8(DI8),
		.DIB0(DI9), .DIB1(DI10), .DIB2(DI11), .DIB3(DI12), .DIB4(DI13), .DIB5(DI14), .DIB6(DI15), .DIB7(DI16), .DIB8(DI17),
		.ADA0(BE0), .ADA1(BE1), .ADA2(1'b0), .ADA3(1'b0), .ADA4(ADW0), .ADA5(ADW1), .ADA6(ADW2), .ADA7(ADW3), .ADA8(ADW4), .ADA9(ADW5), .ADA10(ADW6), .ADA11(ADW7), .ADA12(ADW8),
		.ADB0(ADR0), .ADB1(ADR1), .ADB2(ADR2), .ADB3(ADR3), .ADB4(ADR4), .ADB5(ADR5), .ADB6(ADR6), .ADB7(ADR7), .ADB8(ADR8), .ADB9(ADR9), .ADB10(ADR10), .ADB11(ADR11), .ADB12(ADR12),
		.CEA(CEW), .OCEA(1'b1), .CLKA(CLKW), .WEA(1'b1), .RSTA(RST), .CSA0(CSW0), .CSA1(CSW1), .CSA2(CSW2),
		.CEB(CER), .OCEB(OCER), .CLKB(CLKR), .WEB(1'b0), .RSTB(RST), .CSB0(CSR0), .CSB1(CSR1), .CSB2(CSR2),
		.DOB0(DO0), .DOB1(DO1), .DOB2(DO2), .DOB3(DO3), .DOB4(DO4), .DOB5(DO5), .DOB6(DO6), .DOB7(DO7), .DOB8(DO8),
		.DOA0(DO9), .DOA1(DO10), .DOA2(DO11), .DOA3(DO12), .DOA4(DO13), .DOA5(DO14), .DOA6(DO15), .DOA7(DO16), .DOA8(DO17));
endmodule

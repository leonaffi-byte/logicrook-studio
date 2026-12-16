#!/usr/bin/env python3
# gen_nexus_cover.py   writes designs/cov_*_lifcl: small designs for what the benchmark suite leaves out of the Nexus check (LUT RAM with contents, EBR widths and modes, two-port EBR, async and
# falling-edge flip-flops, multiplier register and sign variants, shared registers on a multiplier; since 2026-11-03 a bidirectional pad, a DCC with a live enable, an EBR output register, a PLL
# and the oscillator, 18 x 36 and 36 x 36 multipliers, 9 x 9 ones, the pre-adder, the accumulator, large RAM), and designs the check must refuse (none left: the 36 x 36 multiplier was the last, checked since 2026-11-03).
# All have the ports and pins of fir_lifcl: clk, rst, din[7:0], load, cidx[2:0], dout[15:0]. Each output changes with its inputs, so a wrong block shows.
# Rebuilt on 2026-11-03 from the designs it had written (a failed edit emptied it); the bodies are those designs, byte for byte.
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DES = os.path.join(HERE, "..", "designs")
PINS = open(os.path.join(DES, "fir_lifcl", "pins.pdc")).read()
HEAD = "module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);\n"
D = {
	"lutram": """	reg [3:0] m [0:15]; reg [7:0] a = 0;
	integer i;
	initial for (i = 0; i < 16; i = i + 1) m[i] = (i * 7) ^ 5;
	wire [3:0] q = m[din[3:0]];
	always @(posedge clk) begin
		if (load) m[cidx ^ din[7:4]] <= din[3:0] ^ a[3:0];
		a <= a + 1;
		dout <= {a, q, q ^ din[3:0], m[a[3:0]]};
	end
""",
	"ebrx1": """	reg m [0:8191]; reg q; reg [12:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[12:3], cidx}] <= din[0]; q <= m[{a[12:8], din}]; a <= a + 1; dout <= {dout[14:0], q}; end
""",
	"ebrx2": """	reg [1:0] m [0:4095]; reg [1:0] q; reg [11:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[11:3], cidx}] <= din[1:0]; q <= m[{a[11:8], din}]; a <= a + 1; dout <= {dout[13:0], q}; end
""",
	"ebrx4": """	reg [3:0] m [0:2047]; reg [3:0] q; reg [10:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[10:3], cidx}] <= din[3:0]; q <= m[{a[10:8], din}]; a <= a + 1; dout <= {dout[11:0], q}; end
""",
	"ebrx9": """	reg [8:0] m [0:1023]; reg [8:0] q; reg [9:0] a = 0; integer i;
	initial for (i = 0; i < 1024; i = i + 1) m[i] = (i * 37) ^ 9'h155;
	always @(posedge clk) begin if (load) m[{a[9:3], cidx}] <= {din[0], din}; q <= m[{a[9:8], din}]; a <= a + 1; dout <= {dout[6:0], q}; end
""",
	"ebrx18": """	reg [17:0] m [0:511]; reg [17:0] q; reg [8:0] a = 0; integer i;
	initial for (i = 0; i < 512; i = i + 1) m[i] = (i * 1021) ^ 18'h15555;
	always @(posedge clk) begin if (load) m[{a[8:3], cidx}] <= {din, din, din[1:0]}; q <= m[{a[8], din}]; a <= a + 1; dout <= q[15:0] ^ {q[17:16], 14'b0}; end
""",
	"ebrx36": """	reg [35:0] m [0:511]; reg [35:0] q; reg [8:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[8:3], cidx}] <= {din, din, din, din, din[3:0]}; q <= m[{a[8], din}]; a <= a + 1; dout <= q[15:0] ^ q[31:16] ^ {q[35:32], 12'b0}; end
""",
	"carry": """	reg [15:0] a = 0, b = 0;
	always @(posedge clk) begin if (rst) a <= 0; else a <= a + din; b <= b - {din, cidx}; dout <= (a < b) ? a + b : a - b; end
""",
	"dccgate": """	wire c; (* keep *) DCC gated(.CLKI(clk), .CE(load), .CLKO(c)); reg [15:0] r = 0;
	always @(posedge c) r <= r + 1; always @(posedge clk) dout <= r;
""",
	# the clock switch (DCS) in a static mode: BUF0 passes CLK0, BUF1 CLK1, VCC and GND hold the output. dcs: a counter clocked through it; dcsdef: no DCSMODE,
	# the library's GND (nextpnr wrote VCC before patch 0008), the output read as data through a flip-flop clocked by it never ticking
	"dcs": """	wire c; reg [3:0] dv = 0; (* keep *) DCS #(.DCSMODE("BUF0")) sw(.CLK0(clk), .CLK1(dv[3]), .SEL(load), .SELFORCE(1'b0), .DCSOUT(c)); reg [15:0] r = 0;
	always @(posedge clk) dv <= dv + 1;
	always @(posedge c) r <= r + {din, 1'b1}; always @(posedge clk) dout <= r;
""",
	"dcsdef": """	wire c; (* keep *) DCS sw(.CLK0(clk), .CLK1(clk), .SEL(load), .SELFORCE(1'b0), .DCSOUT(c)); reg [15:0] r = 0;
	always @(posedge c) r <= r + {din, 1'b1}; always @(posedge clk) dout <= r ^ {din, din};
""",
	"dot": """	reg [7:0] a0, b0, a1, b1, a2, b2, a3, b3; reg [17:0] s;
	always @(posedge clk) begin a0 <= din; b0 <= {cidx, load, din[3:0]}; a1 <= a0 ^ 8'h5a; b1 <= b0; a2 <= {a1[3:0], a1[7:4]}; b2 <= b1 ^ a0; a3 <= a2; b3 <= b2;
		s <= a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3; dout <= s[17:2] ^ {a3, b3}; end
""",
	"dotreg": """	reg [8:0] a0, a1, a2, a3, b0, b1, b2, b3; reg [53:0] c; wire [53:0] z;
	always @(posedge clk) begin a0 <= {din, load}; a1 <= a0 ^ 9'h0a5; a2 <= {a1[3:0], a1[8:4]}; a3 <= a2; b0 <= {cidx, din[5:0]}; b1 <= b0 ^ {a0[4:0], 4'h3}; b2 <= b1;
		b3 <= b2 ^ 9'h1c3; c <= {c[45:0], din}; dout <= z[53:38] ^ z[15:0] ^ z[31:16]; end
	MULTADDSUB9X9WIDE #(.REGINPUTAB0("REGISTER"), .REGINPUTAB1("BYPASS"), .REGINPUTAB2("REGISTER"), .REGINPUTAB3("REGISTER"), .REGINPUTC("REGISTER"),
		.REGADDSUB("REGISTER"), .REGLOADC("REGISTER"), .REGLOADC2("REGISTER"), .REGPIPELINE("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (
		.A0(a0), .B0(b0), .A1(a1), .B1(b1), .A2(a2), .B2(b2), .A3(a3), .B3(b3), .C(c), .CLK(clk), .CEA0A1(load), .CEA2A3(1'b1), .RSTA0A1(rst), .RSTA2A3(1'b0),
		.CEB0B1(1'b1), .CEB2B3(din[7]), .RSTB0B1(1'b0), .RSTB2B3(rst), .CEC(din[6]), .RSTC(1'b0), .CECTRL(1'b1), .RSTCTRL(1'b0), .SIGNED(cidx[2]), .RSTPIPE(rst),
		.CEPIPE(1'b1), .RSTOUT(rst), .CEOUT(din[5]), .LOADC(cidx[1]), .ADDSUB({cidx[0], din[4], cidx[1], din[3]}), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULTADDSUB9X9WIDE(input [8:0] A0, B0, A1, B1, A2, B2, A3, B3, input [53:0] C, input CLK, CEA0A1, CEA2A3, RSTA0A1, RSTA2A3, CEB0B1, CEB2B3, RSTB0B1, RSTB2B3,
	input CEC, RSTC, CECTRL, RSTCTRL, SIGNED, RSTPIPE, CEPIPE, RSTOUT, CEOUT, LOADC, input [3:0] ADDSUB, output reg [53:0] Z = 0);
	parameter REGINPUTAB0 = "", REGINPUTAB1 = "", REGINPUTAB2 = "", REGINPUTAB3 = "", REGINPUTC = "", REGADDSUB = "", REGLOADC = "", REGLOADC2 = "", REGPIPELINE = "",
		REGOUTPUT = "", RESETMODE = "", GSR = "";
	// every register on but the inputs of product 1 (REGINPUTAB1 BYPASS); the sign goes with each operand
	reg [9:0] ra0 = 0, ra1 = 0, ra2 = 0, ra3 = 0, rb0 = 0, rb1 = 0, rb2 = 0, rb3 = 0; reg [17:0] p0 = 0, p1 = 0, p2 = 0, p3 = 0;
	reg [53:0] c1 = 0, c2 = 0; reg [4:0] as1 = 0, as2 = 0; reg l1 = 0, l2 = 0;
	wire [9:0] a0 = ra0, b0 = rb0, a1 = REGINPUTAB1 == "REGISTER" ? ra1 : {SIGNED, A1}, b1 = REGINPUTAB1 == "REGISTER" ? rb1 : {SIGNED, B1}, a2 = ra2, b2 = rb2, a3 = ra3, b3 = rb3;
	function [17:0] mul(input [9:0] a, b); mul = {{9{a[9] & a[8]}}, a[8:0]} * {{9{b[9] & b[8]}}, b[8:0]}; endfunction
	wire sg = as2[4];
	wire [18:0] e0 = {sg & p0[17], p0}, e1 = {sg & p1[17], p1}, e2 = {sg & p2[17], p2}, e3 = {sg & p3[17], p3};
	wire [18:0] s0 = as2[2] ? e0 - e1 : e0 + e1, s1 = as2[3] ? e2 - e3 : e2 + e3;
	wire [53:0] x0 = {{35{sg & s0[18]}}, s0}, x1 = {{35{sg & s1[18]}}, s1};
	always @(posedge CLK) begin
		if (RSTA0A1) begin ra0 <= 0; ra1 <= 0; end else if (CEA0A1) begin ra0 <= {SIGNED, A0}; ra1 <= {SIGNED, A1}; end
		if (RSTA2A3) begin ra2 <= 0; ra3 <= 0; end else if (CEA2A3) begin ra2 <= {SIGNED, A2}; ra3 <= {SIGNED, A3}; end
		if (RSTB0B1) begin rb0 <= 0; rb1 <= 0; end else if (CEB0B1) begin rb0 <= {SIGNED, B0}; rb1 <= {SIGNED, B1}; end
		if (RSTB2B3) begin rb2 <= 0; rb3 <= 0; end else if (CEB2B3) begin rb2 <= {SIGNED, B2}; rb3 <= {SIGNED, B3}; end
		if (RSTPIPE) begin p0 <= 0; p1 <= 0; p2 <= 0; p3 <= 0; end else if (CEPIPE) begin p0 <= mul(a0, b0); p1 <= mul(a1, b1); p2 <= mul(a2, b2); p3 <= mul(a3, b3); end
		if (RSTC) begin c1 <= 0; c2 <= 0; end else if (CEC) begin c1 <= C; c2 <= c1; end
		if (RSTCTRL) begin as1 <= 0; as2 <= 0; l1 <= 0; l2 <= 0; end else if (CECTRL) begin as1 <= {SIGNED, ADDSUB}; as2 <= as1; l1 <= LOADC; l2 <= l1; end
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= (l2 ? c2 : Z) + (as2[0] ? -x1 : x1) + (as2[1] ? -x0 : x0);
	end
""",
	"dotsgn": """	reg signed [7:0] a0, b0, a1, b1, a2, b2, a3, b3; reg signed [19:0] s;
	always @(posedge clk) begin a0 <= din; b0 <= {cidx, load, din[3:0]}; a1 <= a0 ^ 8'h5a; b1 <= b0; a2 <= {a1[3:0], a1[7:4]}; b2 <= b1 ^ a0; a3 <= a2; b3 <= b2;
		s <= a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3; dout <= s[19:4] ^ {a3, b3}; end
""",
	"ebrbe": """	reg [17:0] m [0:511]; reg [17:0] q; reg [8:0] a = 0;
	always @(posedge clk) begin
		if (load & din[0]) m[{a[8:3], cidx}][8:0] <= {din[0], din};
		if (load & din[1]) m[{a[8:3], cidx}][17:9] <= {din[1], din};
		q <= m[{a[8], din}]; a <= a + 1; dout <= q[15:0] ^ {q[17:16], 14'b0};
	end
""",
	"ebrdp": """	wire [17:0] doa, dob; reg [9:0] a = 0;
	wire [9:0] aa = {a[9:3], cidx}, ab = {a[3:0], din[5:0]};
	DP16K #(.DATA_WIDTH_A("X9"), .DATA_WIDTH_B("X9"), .OUTREG_A("BYPASSED"), .OUTREG_B("BYPASSED"), .RESETMODE_A("SYNC"), .RESETMODE_B("SYNC"), .GSR("DISABLED"), .ASYNC_RST_RELEASE_A("SYNC"), .ASYNC_RST_RELEASE_B("SYNC"), .CSDECODE_A("111"), .CSDECODE_B("111"))
		u(.DIA({9'b0, din[0], din}), .DIB({9'b0, din, din[1]}), .ADA({1'b0, aa, 3'b0}), .ADB({1'b0, ab, 3'b0}), .CLKA(clk), .CLKB(clk), .CEA(1'b1), .CEB(din[6]), .WEA(load), .WEB(din[7]), .CSA(3'b111), .CSB(3'b111), .RSTA(1'b0), .RSTB(rst), .DOA(doa), .DOB(dob));
	always @(posedge clk) begin a <= a + 1; dout <= {doa[7:0], dob[7:0]}; end
endmodule
`ifndef SYNTHESIS
module DP16K(input [17:0] DIA, DIB, input [13:0] ADA, ADB, input CLKA, CLKB, CEA, CEB, WEA, WEB, input [2:0] CSA, CSB, input RSTA, RSTB, output reg [17:0] DOA, DOB);
	parameter DATA_WIDTH_A = "", DATA_WIDTH_B = "", OUTREG_A = "", OUTREG_B = "", RESETMODE_A = "", RESETMODE_B = "", GSR = "", ASYNC_RST_RELEASE_A = "", ASYNC_RST_RELEASE_B = "", CSDECODE_A = "", CSDECODE_B = "";
	reg [8:0] m [0:2047]; integer i;
	initial begin DOA = 0; DOB = 0; for (i = 0; i < 2048; i = i + 1) m[i] = 0; end
	always @(posedge CLKA) if (CEA) begin if (WEA) m[ADA[13:3]] <= DIA[8:0]; if (RSTA) DOA <= 0; else if (!WEA) DOA <= m[ADA[13:3]]; end
	always @(posedge CLKB) if (CEB) begin if (WEB) m[ADB[13:3]] <= DIB[8:0]; if (RSTB) DOB <= 0; else if (!WEB) DOB <= m[ADB[13:3]]; end
""",
	"ebroutreg": """	wire [8:0] q; PDPSC16K #(.DATA_WIDTH_W("X9"), .DATA_WIDTH_R("X9"), .OUTREG("USED"), .RESETMODE("SYNC"), .ASYNC_RST_RELEASE("SYNC"), .GSR("DISABLED"), .CSDECODE_W("111"), .CSDECODE_R("111"), .ECC("DISABLED"))
		u(.DI({27'b0, din[0], din}), .ADW({2'b0, cidx, din[7:0], 1'b0}), .ADR({2'b0, din, cidx, 1'b0}), .CLK(clk), .CEW(load), .CER(1'b1), .CSW(3'b111), .CSR(3'b111), .RST(rst), .DO({nc, q}));
	wire [26:0] nc;
	always @(posedge clk) dout <= q;
endmodule
`ifndef SYNTHESIS
module PDPSC16K(input [35:0] DI, input [13:0] ADW, ADR, input CLK, CEW, CER, input [2:0] CSW, CSR, input RST, output [35:0] DO);
	parameter DATA_WIDTH_W = "", DATA_WIDTH_R = "", OUTREG = "", RESETMODE = "", ASYNC_RST_RELEASE = "", GSR = "", CSDECODE_W = "", CSDECODE_R = "", ECC = "";
	reg [8:0] m [0:2047]; reg [8:0] q = 0, r = 0; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = 0;
	always @(posedge CLK) begin if (CEW) m[ADW[13:3]] <= DI[8:0]; if (CER) begin q <= RST ? 9'd0 : m[ADR[13:3]]; r <= RST ? 9'd0 : q; end end
	assign DO = {27'b0, OUTREG == "USED" ? r : q};
""",
	"ebrrst": """	reg [8:0] m [0:511]; reg [8:0] q; reg [8:0] a = 0;
	always @(posedge clk) begin
		if (load) m[{a[8:3], cidx}] <= {din[0], din};
		if (rst) q <= 0; else q <= m[{a[8], din}];
		a <= a + 1; dout <= {dout[6:0], q};
	end
""",
	"ffmix": """	reg a = 0, b = 1, c = 0, d = 1, e = 0, f = 1; reg [9:0] g = 0;
	always @(posedge clk, posedge rst) if (rst) a <= 0; else if (load) a <= din[0];
	always @(posedge clk, posedge rst) if (rst) b <= 1; else if (load) b <= din[1];
	always @(posedge clk) if (rst) c <= 0; else if (load) c <= din[2];
	always @(posedge clk) if (rst) d <= 1; else if (load) d <= din[3];
	always @(negedge clk) e <= din[4] ^ a;
	always @(negedge clk) if (load) f <= din[5] ^ b;
	always @(posedge clk) begin g <= {g[8:0], din[6] ^ e ^ f}; dout <= {a, b, c, d, e, f, g}; end
""",
	# large RAM (LRAM): Yosys maps a big memory to DPSC512K (16k x 32, two read/write ports, byte enables); lram is single port with contents, lram2 a write port that reads when it does not write, with a reset, and a read port (Yosys 0.70 infers neither byte enables nor two write ports into LRAM)
	"lram": """	(* lram *) reg [31:0] m [0:16383]; reg [31:0] q; reg [13:0] a = 0; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i * 32'h9e3779b1;
	always @(posedge clk) begin if (load) m[{a[13:3], cidx}] <= {din, din ^ 8'h5a, a[7:0], din}; q <= m[{a[13:8], din}]; a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
""",
	"lram2": """	(* lram *) reg [31:0] m [0:16383]; reg [31:0] qa, qb; reg [13:0] a = 0; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = 0;	// the block starts cleared; said here so that the simulation of the source knows it
	wire [13:0] pa = {a[13:8], din}, pb = {cidx, din, a[2:0]};
	always @(posedge clk) begin
		if (load) m[pa] <= {a, din, a[9:0]};
		if (!load) begin if (rst) qa <= 0; else qa <= m[pa]; end
		qb <= m[pb];
		a <= a + 1; dout <= qa[31:16] ^ qa[15:0] ^ qb[23:8];
	end
""",
	# block RAM as lram2: one port writes and, when it does not, reads with a reset; a second read port. Yosys maps it on DP16K with the reset straight on RSTA
	"ebrdprst": """	reg [8:0] m [0:2047]; reg [8:0] qa, qb; reg [10:0] a = 0; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = 0;
	wire [10:0] pa = {a[10:8], din}, pb = {cidx, din};
	always @(posedge clk) begin
		if (load) m[pa] <= {a[8:0] ^ {din, 1'b1}};
		if (!load) begin if (rst) qa <= 0; else qa <= m[pa]; end
		qb <= m[pb];
		a <= a + 1; dout <= {qa[8:1], qb[8:1]};
	end
""",
	# large RAM by hand (Yosys infers neither): SP512K, single port, nextpnr's EBR_SP_EN, asynchronous reset, contents in two INITVALs; PDPSC512K, a write and a read port.
	# GSR and ECC_BYTE_SEL are set: the library's defaults (GSR on, ECC) have no model. The models below are tools/nexus_ebr_sim.v's NX_LRAM on one port, the same assumptions.
	"lramsp": """	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	SP512K #(.OUTREG("NO_REG"), .GSR("DISABLED"), .RESETMODE("ASYNC"), .ASYNC_RESET_RELEASE("SYNC"), .ECC_BYTE_SEL("BYTE_EN"),
		.INITVAL_00({64{80'h00_1234_5678_00_9abc_def0}}), .INITVAL_7F({128{40'h00_c3a5_5a3c}})) m (.DI({din, a[7:0], din ^ 8'h5a, cidx, load, a[3:0]}),
		.AD({a[13], {6{a[12]}}, din[6:0]}), .CLK(clk), .CE(din[7] | load), .WE(load), .CS(1'b1), .RSTOUT(rst), .CEOUT(1'b1), .BYTEEN_N({cidx[0], 2'b00, cidx[1]}), .DO(q));
endmodule
`ifndef SYNTHESIS
module SP512K(input [31:0] DI, input [13:0] AD, input CLK, CE, WE, CS, RSTOUT, CEOUT, input [3:0] BYTEEN_N, output reg [31:0] DO = 0, output [1:0] ERRDECA, ERRDECB);
	parameter OUTREG = "", GSR = "", RESETMODE = "", ASYNC_RESET_RELEASE = "", ECC_BYTE_SEL = "";
	parameter [5119:0] INITVAL_00 = 0, INITVAL_7F = 0;
	reg [31:0] m [0:16383]; integer i, j;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i < 128 ? INITVAL_00[i * 40 +: 32] : i >= 16256 ? INITVAL_7F[(i - 16256) * 40 +: 32] : 0;
	// a write stores the enabled bytes and keeps DO; a read otherwise; the reset clears DO at once (ASYNC only here)
	always @(posedge CLK) if (CE && CS && WE) for (j = 0; j < 4; j = j + 1) if (!BYTEEN_N[j]) m[AD][j * 8 +: 8] <= DI[j * 8 +: 8];
	always @(posedge CLK, posedge RSTOUT) if (RSTOUT) DO <= 0; else if (CE && CS && !WE) DO <= m[AD];
""",
	"lrampdp": """	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	PDPSC512K #(.OUTREG("NO_REG"), .GSR("DISABLED"), .RESETMODE("SYNC"), .ASYNC_RESET_RELEASE("SYNC"), .ECC_BYTE_SEL("BYTE_EN"), .INITVAL_00({128{40'h00_0f1e_2d3c}}))
		m (.DI({a, din, cidx, load, din[5:0]}), .ADW({a[13:8], din}), .ADR({a[13:8], din ^ {cidx, load, 4'h0}}), .CLK(clk), .CEW(load), .CER(~din[0]), .WE(cidx[2] | load),
		.CSW(1'b1), .CSR(1'b1), .RSTR(rst), .BYTEEN_N({cidx[1:0], ~cidx[1:0]}), .DO(q));
endmodule
`ifndef SYNTHESIS
module PDPSC512K(input [31:0] DI, input [13:0] ADW, ADR, input CLK, CEW, CER, WE, CSW, CSR, RSTR, input [3:0] BYTEEN_N, output reg [31:0] DO = 0, output [1:0] ERRDECA, ERRDECB);
	parameter OUTREG = "", GSR = "", RESETMODE = "", ASYNC_RESET_RELEASE = "", ECC_BYTE_SEL = "";
	parameter [5119:0] INITVAL_00 = 0;
	reg [31:0] m [0:16383]; integer i, j;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i < 128 ? INITVAL_00[i * 40 +: 32] : 0;
	// write port: CEW and WE store the enabled bytes; read port: CER reads, the old word on the written address; RSTR clears DO in place of a read (SYNC only here)
	always @(posedge CLK) if (CEW && CSW && WE) for (j = 0; j < 4; j = j + 1) if (!BYTEEN_N[j]) m[ADW][j * 8 +: 8] <= DI[j * 8 +: 8];
	always @(posedge CLK) if (CER && CSR) DO <= RSTR ? 0 : m[ADR];
""",
	# the accumulator (ACC54): Yosys 0.70 (with patch 0003) maps c + a * b to MULTADDSUB18X18 and a sum of four small products to MULTADDSUB9X9WIDE
	"mac": """	reg [15:0] a, b; reg [35:0] acc;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; b <= {din[3:0], din, cidx, load}; if (rst) acc <= 0; else acc <= acc + a * b; dout <= acc[35:20] ^ acc[15:0]; end
""",
	# macreg, dotreg: the two accumulator macros instantiated with every register on and their controls live (load, add/sub, sign, carry in, enables, resets)
	"macreg": """	reg [17:0] a, b; reg [53:0] c; wire [53:0] z;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c, cidx[1:0]}; b <= {din[3:0], din, cidx, load, din[1:0]}; c <= {c[45:0], din}; dout <= z[53:38] ^ z[15:0] ^ z[31:16]; end
	MULTADDSUB18X18 #(.REGINPUTA("REGISTER"), .REGINPUTB("REGISTER"), .REGINPUTC("REGISTER"), .REGADDSUB("REGISTER"), .REGLOADC("REGISTER"), .REGLOADC2("REGISTER"),
		.REGCIN("REGISTER"), .REGPIPELINE("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (.A(a), .B(b), .C(c), .CLK(clk), .CEA(load), .RSTA(rst),
		.CEB(1'b1), .RSTB(1'b0), .CEC(din[7]), .RSTC(1'b0), .SIGNED(cidx[2]), .RSTPIPE(rst), .CEPIPE(1'b1), .RSTCTRL(1'b0), .CECTRL(1'b1), .RSTCIN(1'b0),
		.CECIN(1'b1), .LOADC(cidx[1]), .ADDSUB(cidx[0]), .Z(z), .RSTOUT(rst), .CEOUT(din[6]), .CIN(din[5]));
endmodule
`ifndef SYNTHESIS
module MULTADDSUB18X18(input [17:0] A, B, input [53:0] C, input CLK, CEA, RSTA, CEB, RSTB, CEC, RSTC, SIGNED, RSTPIPE, CEPIPE, RSTCTRL, CECTRL, RSTCIN, CECIN,
	input LOADC, ADDSUB, RSTOUT, CEOUT, CIN, output reg [53:0] Z = 0);
	parameter REGINPUTA = "", REGINPUTB = "", REGINPUTC = "", REGADDSUB = "", REGLOADC = "", REGLOADC2 = "", REGCIN = "", REGPIPELINE = "", REGOUTPUT = "", RESETMODE = "", GSR = "";
	// every register on: inputs (the sign with them), C twice, the product, add/sub with the sign twice, load twice, carry in twice, the sum
	reg [18:0] ra = 0, rb = 0; reg [53:0] c1 = 0, c2 = 0; reg [35:0] p = 0; reg [1:0] as1 = 0, as2 = 0; reg l1 = 0, l2 = 0, ci1 = 0, ci2 = 0;
	wire [35:0] m = {{18{ra[18] & ra[17]}}, ra[17:0]} * {{18{rb[18] & rb[17]}}, rb[17:0]};
	wire [53:0] me = {{18{as2[1] & p[35]}}, p};
	always @(posedge CLK) begin
		if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNED, A};
		if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNED, B};
		if (RSTC) begin c1 <= 0; c2 <= 0; end else if (CEC) begin c1 <= C; c2 <= c1; end
		if (RSTPIPE) p <= 0; else if (CEPIPE) p <= m;
		if (RSTCTRL) begin as1 <= 0; as2 <= 0; l1 <= 0; l2 <= 0; end else if (CECTRL) begin as1 <= {SIGNED, ADDSUB}; as2 <= as1; l1 <= LOADC; l2 <= l1; end
		if (RSTCIN) begin ci1 <= 0; ci2 <= 0; end else if (CECIN) begin ci1 <= CIN; ci2 <= ci1; end
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= (l2 ? c2 : Z) + ci2 + (as2[0] ? -me : me);
	end
""",
	"macsub": """	reg signed [15:0] a, b; reg signed [35:0] c, r;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; b <= {din[3:0], din, cidx, load}; c <= {c[27:0], din}; r <= c - a * b; dout <= r[35:20] ^ r[15:0]; end
""",
	# wide multipliers (nextpnr splits them over lanes, tools/nexus_vlog.py wide_mode): 18 x 36 with enables and resets, 36 x 36 fed by a shift register, signed 36 x 36 with a reset product
	"mul1836": """	reg [17:0] x; reg [35:0] y; reg [53:0] p;
	always @(posedge clk) begin if (rst) x <= 0; else x <= {din, din ^ 8'ha5, cidx[1:0]}; if (load) y <= {din, din, din, din ^ 8'h3c, cidx, load}; p <= x * y; dout <= p[53:38] ^ p[35:20] ^ p[15:0]; end
""",
	"mul36": """	reg [35:0] x, y; reg [71:0] p;
	always @(posedge clk) begin x <= {din, din ^ 8'h5a, din, cidx, load, din[3:0], din[7]}; y <= {y[27:0], din}; p <= x * y; dout <= p[55:40] ^ p[15:0]; end
""",
	"mul36s": """	reg signed [35:0] x, y; reg signed [71:0] p;
	always @(posedge clk) begin x <= {din, din, din, din, cidx, load}; if (load) y <= {din ^ 8'h96, din, cidx, din, load, din}; if (rst) p <= 0; else p <= x * y; dout <= p[71:56] ^ p[39:24] ^ p[15:0]; end
""",
	# MULT9X9: Yosys infers it for small products with no register to absorb (four here, one signed); mul9reg instantiates it with every register on
	"mul9": """	reg [8:0] a0, a1, a2, a3, b0, b1, b2, b3;
	wire [17:0] p0 = a0 * b0, p2 = a2 * b2, p3 = a3 * b3; wire signed [17:0] p1 = $signed(a1) * $signed(b1);
	always @(posedge clk) begin a0 <= {din, load}; a1 <= a0; a2 <= a1; a3 <= a2; b0 <= {cidx, din[5:0]}; b1 <= b0 ^ 9'h0f3; b2 <= b1; b3 <= b2;
		dout <= p0[17:2] ^ p1[15:0] ^ p2[17:2] ^ {p3[7:0], p3[17:10]} ^ {a3[6:0], b3}; end
""",
	"mul9reg": """	reg [8:0] a, b; wire [17:0] z;
	always @(posedge clk) begin a <= {din, load}; b <= {cidx, din[7:2]}; dout <= z[17:2] ^ {a[6:0], b}; end
	MULT9X9 #(.REGINPUTA("REGISTER"), .REGINPUTB("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (.A(a), .B(b), .CLK(clk), .CEA(load), .RSTA(rst),
		.CEB(1'b1), .RSTB(1'b0), .CEOUT(1'b1), .RSTOUT(rst), .SIGNEDA(din[0]), .SIGNEDB(1'b0), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULT9X9(input [8:0] A, B, input CLK, CEA, RSTA, CEB, RSTB, CEOUT, RSTOUT, SIGNEDA, SIGNEDB, output [17:0] Z);
	parameter REGINPUTA = "", REGINPUTB = "", REGOUTPUT = "", RESETMODE = "", GSR = "";
	reg [9:0] ra = 0, rb = 0; reg [17:0] rz = 0;
	wire [9:0] a = REGINPUTA == "REGISTER" ? ra : {SIGNEDA, A}, b = REGINPUTB == "REGISTER" ? rb : {SIGNEDB, B};
	wire [17:0] m = {{9{a[9] & a[8]}}, a[8:0]} * {{9{b[9] & b[8]}}, b[8:0]};
	always @(posedge CLK) begin if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNEDA, A}; if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNEDB, B};
		if (RSTOUT) rz <= 0; else if (CEOUT) rz <= m; end
	assign Z = REGOUTPUT == "REGISTER" ? rz : m;
""",
	"mulcomb": """	reg [7:0] x, y; wire [15:0] w = x * y;
	always @(posedge clk) begin x <= din; y <= {din[3:0], cidx, load}; dout <= w; end
""",
	# muldef: MULT18X18 instantiated with no parameters, so every register takes the library's default (REGISTER in Yosys' cells_sim_nexus.v; nextpnr patch 0004)
	"muldef": """	reg [17:0] a, b; wire [35:0] z;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c, cidx[1:0]}; b <= {din[3:0], din, cidx, load, din[1:0]}; dout <= z[35:20] ^ z[15:0]; end
	MULT18X18 m (.A(a), .B(b), .CLK(clk), .CEA(load), .RSTA(rst), .CEB(1'b1), .RSTB(1'b0), .CEOUT(1'b1), .RSTOUT(rst), .SIGNEDA(cidx[2]), .SIGNEDB(cidx[1]), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULT18X18(input [17:0] A, B, input CLK, CEA, RSTA, CEB, RSTB, CEOUT, RSTOUT, SIGNEDA, SIGNEDB, output reg [35:0] Z = 0);
	parameter REGINPUTA = "REGISTER", REGINPUTB = "REGISTER", REGOUTPUT = "REGISTER", GSR = "ENABLED", RESETMODE = "SYNC";
	// the defaults: inputs (with their signs) and the product registered
	reg [18:0] ra = 0, rb = 0;
	wire [35:0] m = {{18{ra[18] & ra[17]}}, ra[17:0]} * {{18{rb[18] & rb[17]}}, rb[17:0]};
	always @(posedge CLK) begin if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNEDA, A}; if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNEDB, B};
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= m; end
""",
	"mulinreg": """	reg signed [8:0] x, y; reg signed [17:0] p;
	always @(posedge clk) begin x <= {din[7], din}; y <= {cidx, load, din[3:0], din[7]}; p <= x * y; dout <= p[15:0]; end
""",
	"mulout": """	reg [15:0] p; wire [15:0] w = din * {load, cidx, din[3:0]};
	always @(posedge clk) if (rst) p <= 0; else p <= w;
	always @(posedge clk) dout <= p;
""",
	"mulsgn": """	reg signed [17:0] x, y; reg signed [35:0] p;
	always @(posedge clk) begin if (rst) x <= 0; else x <= {din, din, din[7:6]}; if (load) y <= {din[3:0], din, cidx, 3'b101}; if (rst) p <= 0; else p <= x * y; dout <= p[31:16] ^ p[15:0]; end
""",
	"mulshared": """	reg [15:0] x, y; reg [31:0] p; reg [15:0] t;
	always @(posedge clk) begin x <= {din, din ^ 8'h5a}; y <= x; t <= y; p <= x * {cidx, load, din, din[3:0]}; dout <= p[23:8] ^ t; end
""",
	"mulsquare": """	reg [8:0] x; reg [17:0] p;
	always @(posedge clk) begin x <= {load, din}; p <= x * x; dout <= p[15:0]; end
""",
	"osc": """	wire hf, lf; (* keep *) OSCA #(.HF_CLK_DIV("3"), .LF_OUTPUT_EN("ENABLED"))
		u(.HFOUTEN(load), .HFSDSCEN(1'b0), .HFCLKOUT(hf), .LFCLKOUT(lf));
	reg [7:0] a = 0, b = 0;
	always @(posedge hf) a <= a + din[0];
	always @(posedge lf) b <= b + 1;
	always @(posedge clk) dout <= {a, b};
""",
	"pll": """	wire c, l; (* keep *) PLL #(.ENCLK_CLKOP("ENABLED"), .DIVA("7"), .FBK_MMD_DIG("4"), .REF_MMD_DIG("1"))
		u(.REFCK(clk), .FBKCK(c), .ENCLKOP(1'b1), .PLLRESET(rst), .PLLPOWERDOWN_N(1'b1), .LEGACY(1'b0), .STDBY(1'b0), .CLKOP(c), .LOCK(l));
	reg [14:0] r = 0; always @(posedge c) r <= r + din[0];
	always @(posedge clk) dout <= {r, l};
""",
	# pre-adder: Yosys 0.70 maps (a + c) * b to MULTPREADD18X18 (registered) and a small one to MULTPREADD9X9; preaddsgn is signed with a reset product
	"preadd": """	reg [15:0] a, c, b; reg [35:0] p;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; c <= {cidx, load, din, din[3:0]}; b <= {din[3:0], din, cidx, load}; p <= (a + c) * b; dout <= p[33:18] ^ p[15:0]; end
""",
	"preadd9": """	reg [7:0] a, c, b; wire [17:0] q = (a + c) * b;
	always @(posedge clk) begin a <= din; c <= {cidx, load, din[3:0]}; b <= {din[3:0], din[7:4]} ^ {c[0], a[6:0]}; dout <= q[17:2] ^ {a, b}; end
""",
	"preaddsgn": """	reg signed [15:0] a, c, b; reg signed [35:0] p;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; if (load) c <= {cidx, load, din, din[3:0]}; b <= {din[3:0], din, cidx, load}; if (rst) p <= 0; else p <= (a + c) * b; dout <= p[33:18] ^ p[15:0]; end
""",
	"tristate": ("""	reg d = 0; wire oe = din[0]; assign tio = oe ? d : 1'bz;
	always @(posedge clk) begin d <= din[1]; dout <= {dout[14:0], tio}; end
""", "tio"),
	"widefn": """	reg [15:0] s = 0; wire [15:0] v;
	genvar i; generate for (i = 0; i < 16; i = i + 1) begin assign v[i] = din[i % 8] ? (cidx[0] ? s[(i + 1) % 16] : s[(i + 2) % 16]) : (cidx[1] ? s[(i + 3) % 16] ^ load : s[(i + 4) % 16] & cidx[2]); end endgenerate
	always @(posedge clk) begin s <= v ^ {din, din}; dout <= s; end
""",
}
# designs the check must refuse: name -> (body, extra port, why); the reason goes into the design's REFUSE file (scripts/run_equiv_nexus.sh)
REFUSE = {
	# SP16K by hand (nextpnr patch 0003: port A of a DP16K). nextpnr ties the unused port B's write enable low with WEBMUX INV, and that bit is also PDP16K's
	# mode bit in the database, so the bits fit DP16K and PDP16K, whose models differ for port A's output: the mode cannot be told
	"ebrsp": ("""	reg [10:0] a = 0; wire [17:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= {q[8:0], q[8:2]}; end
	SP16K #(.DATA_WIDTH("X9"), .OUTREG("BYPASSED"), .RESETMODE("SYNC"), .GSR("DISABLED"), .CSDECODE("010"), .ASYNC_RST_RELEASE("SYNC"), .INIT_DATA("STATIC"),
		.INITVAL_00({16{20'b0_101011010_0_011100101}})) m (.DI({9'd0, din ^ a[7:0], load}), .AD({a[10:8], din, 3'b000}), .CLK(clk), .CE(1'b1), .WE(load),
		.CS({1'b0, cidx[2], 1'b0}), .RST(rst), .DO(q));
endmodule
`ifndef SYNTHESIS
module SP16K(input [17:0] DI, input [13:0] AD, input CLK, CE, WE, input [2:0] CS, input RST, output reg [17:0] DO = 0);
	parameter DATA_WIDTH = "", OUTREG = "", RESETMODE = "", GSR = "", CSDECODE = "", ASYNC_RST_RELEASE = "", INIT_DATA = "";
	parameter [319:0] INITVAL_00 = 0;
	reg [8:0] m [0:2047]; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = i < 32 ? INITVAL_00[i * 10 +: 9] : 0;
	// X9 only: the port works when CS equals CSDECODE ("010" here); a write keeps DO; the reset clears DO when the port is enabled, as tools/nexus_ebr_sim.v's DP16K port
	wire sel = CE && CS == 3'b010;
	always @(posedge CLK) if (sel) begin if (WE) m[AD[13:3]] <= DI[8:0]; if (RST) DO <= 0; else if (!WE) DO <= {9'd0, m[AD[13:3]]}; end
""", None, "SP16K: port B's WEBMUX INV is PDP16K's mode bit, so DP16K and PDP16K both fit the bits; the mode cannot be told"),
	# a large RAM with no parameters takes the library's defaults, ECC on and GSR on, which have no model (nextpnr before patch 0007 built it without ECC)
	"lramdef": ("""	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	DPSC512K m (.DIA({din, a[7:0], a[13:6], din ^ 8'h5a}), .DIB(32'd0), .ADA({a[13:8], din}), .ADB(14'd0), .CLK(clk), .CEA(1'b1), .CEB(1'b0), .WEA(load), .WEB(1'b0),
		.CSA(1'b1), .CSB(1'b1), .RSTA(rst), .RSTB(1'b0), .BENA_N(4'd0), .BENB_N(4'd0), .CEOUTA(1'b1), .CEOUTB(1'b1), .DOA(q));
endmodule
`ifndef SYNTHESIS
module DPSC512K(input [31:0] DIA, DIB, input [13:0] ADA, ADB, input CLK, CEA, CEB, WEA, WEB, CSA, CSB, RSTA, RSTB, CEOUTA, CEOUTB, input [3:0] BENA_N, BENB_N,
	output reg [31:0] DOA = 0, output [31:0] DOB, output [1:0] ERRDECA, ERRDECB);
	reg [31:0] m [0:16383]; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = 0;
	always @(posedge CLK) begin if (CEA && WEA) m[ADA] <= DIA; if (CEA && !WEA) DOA <= RSTA ? 0 : m[ADA]; end
""", None, "a DPSC512K with no parameters: ECC_BYTE_SEL ECC_EN and GSR ENABLED (the library's defaults) have no model"),
}


def write(name, body, extra_port=None):
	d = os.path.join(DES, f"cov_{name}_lifcl")
	os.makedirs(d, exist_ok=True)
	head = HEAD
	pins = PINS
	if extra_port:
		head = head.replace(");\n", f", inout {extra_port});\n")
		pins = pins + f"ldc_set_location -site {{M2}} [get_ports {{{extra_port}}}]\nldc_set_port -iobuf {{IO_TYPE=LVCMOS33}} [get_ports {{{extra_port}}}]\n"
	tail = "endmodule\n`endif\n" if "ifndef SYNTHESIS" in body else "endmodule\n"
	open(os.path.join(d, "cov.v"), "w", newline="\n").write(f"// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py\n{head}{body}{tail}")
	open(os.path.join(d, "pins.pdc"), "w", newline="\n").write(pins)
	open(os.path.join(d, "design.cfg"), "w", newline="\n").write('TOP=cov\nFREQ=40\nSRCS="cov.v"\nCLK=clk\nFAMILY=nexus\nYFAM=lifcl\nDEVICE=LIFCL-40-9BG400C\nPACKAGE=CABGA400\n')


for n, body in D.items():
	write(n, *body) if isinstance(body, tuple) else write(n, body)
for n, (body, port, why) in REFUSE.items():
	write(n, body, port)
	open(os.path.join(DES, f"cov_{n}_lifcl", "REFUSE"), "w", newline="\n").write(why + "\n")
print(f"{len(D)} to pass, {len(REFUSE)} to refuse")

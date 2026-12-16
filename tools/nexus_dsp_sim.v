// NX_MULT18X18 (and the wide NX_MULT18X36, NX_MULT36X36 and the small NX_MULT9X9, the pre-adder and the accumulator NX_ACC54 at the end): one 18x18 multiplier in a Nexus DSP block, for netlists decompiled by tools/nexus_vlog.py (ISC). Function as Yosys' MULT18X18 model
// (techlibs/lattice/cells_sim_nexus.v, OXIDE_DSP_SIM); its split into lanes as nextpnr's pack_dsps: A[8:0] on MULT9_Lk, A[17:9] on MULT9_Hk, B likewise on
// PREADD9_Lk, PREADD9_Hk; Z[17:0] and Z[35:18] on two REG18 cells. Every lane has its own register setting, clock, enable and reset, and the model keeps them
// apart, so one wrong lane shows. Sign comes from the H lanes, registered with the data. The internal behaviour of those cores is inferred: nothing open
// documents it, and nextpnr's macro expansion is the only source. See results/nexus-coverage.md.
`timescale 1ns / 1ps
module NX_DSP_REG #(parameter W = 9, parameter USED = "BYPASS", parameter RESET = "SYNC") (input CLK, CE, RST, input [W-1:0] D, output [W-1:0] Q);
	reg [W-1:0] r = 0;
	generate
		if (USED == "BYPASS") assign Q = D;
		else begin
			assign Q = r;
			if (RESET == "ASYNC") begin
				always @(posedge CLK, posedge RST)
					if (RST) r <= 0;
					else if (CE) r <= D;
			end else begin
				always @(posedge CLK)
					if (RST) r <= 0;
					else if (CE) r <= D;
			end
		end
	endgenerate
endmodule

module NX_MULT18X18(
	input [8:0] AL, AH, BL, BH,
	input SAL, SAH, SBL, SBH,
	input CLKAL, CEAL, RSTAL, CLKAH, CEAH, RSTAH, CLKBL, CEBL, RSTBL, CLKBH, CEBH, RSTBH,
	input CLKO0, CEO0, RSTO0, CLKO1, CEO1, RSTO1,
	output [17:0] Z0, Z1
);
	parameter REGAL = "BYPASS", REGAH = "BYPASS", REGBL = "BYPASS", REGBH = "BYPASS", REGO0 = "BYPASS", REGO1 = "BYPASS";
	parameter RESETAL = "SYNC", RESETAH = "SYNC", RESETBL = "SYNC", RESETBH = "SYNC", RESETO0 = "SYNC", RESETO1 = "SYNC";
	wire [8:0] al, bl;
	wire [9:0] ah, bh;
	NX_DSP_REG #(9, REGAL, RESETAL) r_al(CLKAL, CEAL, RSTAL, AL, al);
	NX_DSP_REG #(10, REGAH, RESETAH) r_ah(CLKAH, CEAH, RSTAH, {SAH, AH}, ah);
	NX_DSP_REG #(9, REGBL, RESETBL) r_bl(CLKBL, CEBL, RSTBL, BL, bl);
	NX_DSP_REG #(10, REGBH, RESETBH) r_bh(CLKBH, CEBH, RSTBH, {SBH, BH}, bh);
	wire [17:0] a = {ah[8:0], al}, b = {bh[8:0], bl};
	wire [35:0] ax = {{18{ah[9] & a[17]}}, a}, bx = {{18{bh[9] & b[17]}}, b};
	wire [35:0] m = ax * bx;
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, m[17:0], Z0);
	NX_DSP_REG #(18, REGO1, RESETO1) r_o1(CLKO1, CEO1, RSTO1, m[35:18], Z1);
endmodule

// One lane of a wide multiplier: an 18 x 18 product of its own A and B halves, inputs registered as in NX_MULT18X18, sign-extended to 72 bits
module NX_DSP_LANE #(parameter REGAL = "BYPASS", REGAH = "BYPASS", REGBL = "BYPASS", REGBH = "BYPASS", RESETAL = "SYNC", RESETAH = "SYNC", RESETBL = "SYNC", RESETBH = "SYNC") (
	input [8:0] AL, AH, BL, BH, input SAH, SBH,
	input CLKAL, CEAL, RSTAL, CLKAH, CEAH, RSTAH, CLKBL, CEBL, RSTBL, CLKBH, CEBH, RSTBH,
	output [71:0] M
);
	wire [8:0] al, bl;
	wire [9:0] ah, bh;
	NX_DSP_REG #(9, REGAL, RESETAL) r_al(CLKAL, CEAL, RSTAL, AL, al);
	NX_DSP_REG #(10, REGAH, RESETAH) r_ah(CLKAH, CEAH, RSTAH, {SAH, AH}, ah);
	NX_DSP_REG #(9, REGBL, RESETBL) r_bl(CLKBL, CEBL, RSTBL, BL, bl);
	NX_DSP_REG #(10, REGBH, RESETBH) r_bh(CLKBH, CEBH, RSTBH, {SBH, BH}, bh);
	wire [17:0] a = {ah[8:0], al}, b = {bh[8:0], bl};
	wire [71:0] ax = {{54{ah[9] & a[17]}}, a}, bx = {{54{bh[9] & b[17]}}, b};
	assign M = ax * bx;
endmodule

// NX_MULT18X36, NX_MULT36X36: wide multipliers as nextpnr's pack_dsps splits them (MULT18X36, MULT36X36 of Yosys' cells_sim_nexus.v). Lane r of the cell is
// MULT18 lane r of the group (tools/nexus_vlog.py, wide_mode). 18 x 36: lane 0 is A x B[17:0], lane 1 A x B[35:18], Z = M0 + (M1 << 18) on three REG18.
// 36 x 36: lanes A[17:0] x B[17:0], A[17:0] x B[35:18], A[35:18] x B[17:0], A[35:18] x B[35:18], Z = M0 + (M1 + M2 << 18) + (M3 << 36) on four REG18.
// Each lane's sign comes from its H half (nextpnr connects SIGNEDA, SIGNEDB to the halves holding the top bits only). How the hard block sums the lanes is
// inferred: this is the arithmetic the split implies, nothing open documents it. See results/nexus-coverage.md.
module NX_MULT18X36(
	input [8:0] AL0, AH0, BL0, BH0, AL1, AH1, BL1, BH1,
	input SAL0, SAH0, SBL0, SBH0, SAL1, SAH1, SBL1, SBH1,
	input CLKAL0, CEAL0, RSTAL0, CLKAH0, CEAH0, RSTAH0, CLKBL0, CEBL0, RSTBL0, CLKBH0, CEBH0, RSTBH0,
	input CLKAL1, CEAL1, RSTAL1, CLKAH1, CEAH1, RSTAH1, CLKBL1, CEBL1, RSTBL1, CLKBH1, CEBH1, RSTBH1,
	input CLKO0, CEO0, RSTO0, CLKO1, CEO1, RSTO1, CLKO2, CEO2, RSTO2,
	output [17:0] Z0, Z1, Z2
);
	parameter REGAL0 = "BYPASS", REGAH0 = "BYPASS", REGBL0 = "BYPASS", REGBH0 = "BYPASS", REGAL1 = "BYPASS", REGAH1 = "BYPASS", REGBL1 = "BYPASS", REGBH1 = "BYPASS";
	parameter RESETAL0 = "SYNC", RESETAH0 = "SYNC", RESETBL0 = "SYNC", RESETBH0 = "SYNC", RESETAL1 = "SYNC", RESETAH1 = "SYNC", RESETBL1 = "SYNC", RESETBH1 = "SYNC";
	parameter REGO0 = "BYPASS", REGO1 = "BYPASS", REGO2 = "BYPASS", RESETO0 = "SYNC", RESETO1 = "SYNC", RESETO2 = "SYNC";
	wire [71:0] m0, m1;
	NX_DSP_LANE #(REGAL0, REGAH0, REGBL0, REGBH0, RESETAL0, RESETAH0, RESETBL0, RESETBH0) l0(AL0, AH0, BL0, BH0, SAH0, SBH0,
		CLKAL0, CEAL0, RSTAL0, CLKAH0, CEAH0, RSTAH0, CLKBL0, CEBL0, RSTBL0, CLKBH0, CEBH0, RSTBH0, m0);
	NX_DSP_LANE #(REGAL1, REGAH1, REGBL1, REGBH1, RESETAL1, RESETAH1, RESETBL1, RESETBH1) l1(AL1, AH1, BL1, BH1, SAH1, SBH1,
		CLKAL1, CEAL1, RSTAL1, CLKAH1, CEAH1, RSTAH1, CLKBL1, CEBL1, RSTBL1, CLKBH1, CEBH1, RSTBH1, m1);
	wire [71:0] p = m0 + (m1 << 18);
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, p[17:0], Z0);
	NX_DSP_REG #(18, REGO1, RESETO1) r_o1(CLKO1, CEO1, RSTO1, p[35:18], Z1);
	NX_DSP_REG #(18, REGO2, RESETO2) r_o2(CLKO2, CEO2, RSTO2, p[53:36], Z2);
endmodule

module NX_MULT36X36(
	input [8:0] AL0, AH0, BL0, BH0, AL1, AH1, BL1, BH1, AL2, AH2, BL2, BH2, AL3, AH3, BL3, BH3,
	input SAL0, SAH0, SBL0, SBH0, SAL1, SAH1, SBL1, SBH1, SAL2, SAH2, SBL2, SBH2, SAL3, SAH3, SBL3, SBH3,
	input CLKAL0, CEAL0, RSTAL0, CLKAH0, CEAH0, RSTAH0, CLKBL0, CEBL0, RSTBL0, CLKBH0, CEBH0, RSTBH0,
	input CLKAL1, CEAL1, RSTAL1, CLKAH1, CEAH1, RSTAH1, CLKBL1, CEBL1, RSTBL1, CLKBH1, CEBH1, RSTBH1,
	input CLKAL2, CEAL2, RSTAL2, CLKAH2, CEAH2, RSTAH2, CLKBL2, CEBL2, RSTBL2, CLKBH2, CEBH2, RSTBH2,
	input CLKAL3, CEAL3, RSTAL3, CLKAH3, CEAH3, RSTAH3, CLKBL3, CEBL3, RSTBL3, CLKBH3, CEBH3, RSTBH3,
	input CLKO0, CEO0, RSTO0, CLKO1, CEO1, RSTO1, CLKO2, CEO2, RSTO2, CLKO3, CEO3, RSTO3,
	output [17:0] Z0, Z1, Z2, Z3
);
	parameter REGAL0 = "BYPASS", REGAH0 = "BYPASS", REGBL0 = "BYPASS", REGBH0 = "BYPASS", REGAL1 = "BYPASS", REGAH1 = "BYPASS", REGBL1 = "BYPASS", REGBH1 = "BYPASS";
	parameter REGAL2 = "BYPASS", REGAH2 = "BYPASS", REGBL2 = "BYPASS", REGBH2 = "BYPASS", REGAL3 = "BYPASS", REGAH3 = "BYPASS", REGBL3 = "BYPASS", REGBH3 = "BYPASS";
	parameter RESETAL0 = "SYNC", RESETAH0 = "SYNC", RESETBL0 = "SYNC", RESETBH0 = "SYNC", RESETAL1 = "SYNC", RESETAH1 = "SYNC", RESETBL1 = "SYNC", RESETBH1 = "SYNC";
	parameter RESETAL2 = "SYNC", RESETAH2 = "SYNC", RESETBL2 = "SYNC", RESETBH2 = "SYNC", RESETAL3 = "SYNC", RESETAH3 = "SYNC", RESETBL3 = "SYNC", RESETBH3 = "SYNC";
	parameter REGO0 = "BYPASS", REGO1 = "BYPASS", REGO2 = "BYPASS", REGO3 = "BYPASS", RESETO0 = "SYNC", RESETO1 = "SYNC", RESETO2 = "SYNC", RESETO3 = "SYNC";
	wire [71:0] m0, m1, m2, m3;
	NX_DSP_LANE #(REGAL0, REGAH0, REGBL0, REGBH0, RESETAL0, RESETAH0, RESETBL0, RESETBH0) l0(AL0, AH0, BL0, BH0, SAH0, SBH0,
		CLKAL0, CEAL0, RSTAL0, CLKAH0, CEAH0, RSTAH0, CLKBL0, CEBL0, RSTBL0, CLKBH0, CEBH0, RSTBH0, m0);
	NX_DSP_LANE #(REGAL1, REGAH1, REGBL1, REGBH1, RESETAL1, RESETAH1, RESETBL1, RESETBH1) l1(AL1, AH1, BL1, BH1, SAH1, SBH1,
		CLKAL1, CEAL1, RSTAL1, CLKAH1, CEAH1, RSTAH1, CLKBL1, CEBL1, RSTBL1, CLKBH1, CEBH1, RSTBH1, m1);
	NX_DSP_LANE #(REGAL2, REGAH2, REGBL2, REGBH2, RESETAL2, RESETAH2, RESETBL2, RESETBH2) l2(AL2, AH2, BL2, BH2, SAH2, SBH2,
		CLKAL2, CEAL2, RSTAL2, CLKAH2, CEAH2, RSTAH2, CLKBL2, CEBL2, RSTBL2, CLKBH2, CEBH2, RSTBH2, m2);
	NX_DSP_LANE #(REGAL3, REGAH3, REGBL3, REGBH3, RESETAL3, RESETAH3, RESETBL3, RESETBH3) l3(AL3, AH3, BL3, BH3, SAH3, SBH3,
		CLKAL3, CEAL3, RSTAL3, CLKAH3, CEAH3, RSTAH3, CLKBL3, CEBL3, RSTBL3, CLKBH3, CEBH3, RSTBH3, m3);
	wire [71:0] p = m0 + ((m1 + m2) << 18) + (m3 << 36);
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, p[17:0], Z0);
	NX_DSP_REG #(18, REGO1, RESETO1) r_o1(CLKO1, CEO1, RSTO1, p[35:18], Z1);
	NX_DSP_REG #(18, REGO2, RESETO2) r_o2(CLKO2, CEO2, RSTO2, p[53:36], Z2);
	NX_DSP_REG #(18, REGO3, RESETO3) r_o3(CLKO3, CEO3, RSTO3, p[71:54], Z3);
endmodule

// NX_MULT9X9: one half of a lane alone (MULT18 off), as nextpnr packs Yosys' MULT9X9: A on MULT9, B on PREADD9, Z on that half's REG18. Sign from the
// half's own ASIGNED / BSIGNED, registered with the data. Inferred from nextpnr's macro expansion, as the others.
module NX_MULT9X9(
	input [8:0] A, B, input SA, SB,
	input CLKA, CEA, RSTA, CLKB, CEB, RSTB, CLKO0, CEO0, RSTO0,
	output [17:0] Z0
);
	parameter REGA = "BYPASS", REGB = "BYPASS", REGO0 = "BYPASS", RESETA = "SYNC", RESETB = "SYNC", RESETO0 = "SYNC";
	wire [9:0] a, b;
	NX_DSP_REG #(10, REGA, RESETA) r_a(CLKA, CEA, RSTA, {SA, A}, a);
	NX_DSP_REG #(10, REGB, RESETB) r_b(CLKB, CEB, RSTB, {SB, B}, b);
	wire [17:0] m = {{9{a[9] & a[8]}}, a[8:0]} * {{9{b[9] & b[8]}}, b[8:0]};
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, m, Z0);
endmodule

// NX_MULTPREADD18X18, NX_MULTPREADD9X9: the same with the pre-adder on (BYPASS_PREADD9 USED, C as the operand): A x (B + C). B + C is as wide as B and
// signed when either is, as Yosys' OXIDE_DSP_SIM has it; C has its own register (REGBYPSBL, CECL, RSTCL) and its sign is the top half's C9. Inferred, as above.
module NX_MULTPREADD18X18(
	input [8:0] AL, AH, BL, BH, CL, CH,
	input SAL, SAH, SBL, SBH, SCL, SCH,
	input CLKAL, CEAL, RSTAL, CLKAH, CEAH, RSTAH, CLKBL, CEBL, RSTBL, CLKBH, CEBH, RSTBH, CLKCL, CECL, RSTCL, CLKCH, CECH, RSTCH,
	input CLKO0, CEO0, RSTO0, CLKO1, CEO1, RSTO1,
	output [17:0] Z0, Z1
);
	parameter REGAL = "BYPASS", REGAH = "BYPASS", REGBL = "BYPASS", REGBH = "BYPASS", REGCL = "BYPASS", REGCH = "BYPASS", REGO0 = "BYPASS", REGO1 = "BYPASS";
	parameter RESETAL = "SYNC", RESETAH = "SYNC", RESETBL = "SYNC", RESETBH = "SYNC", RESETCL = "SYNC", RESETCH = "SYNC", RESETO0 = "SYNC", RESETO1 = "SYNC";
	wire [8:0] al, bl, cl;
	wire [9:0] ah, bh, ch;
	NX_DSP_REG #(9, REGAL, RESETAL) r_al(CLKAL, CEAL, RSTAL, AL, al);
	NX_DSP_REG #(10, REGAH, RESETAH) r_ah(CLKAH, CEAH, RSTAH, {SAH, AH}, ah);
	NX_DSP_REG #(9, REGBL, RESETBL) r_bl(CLKBL, CEBL, RSTBL, BL, bl);
	NX_DSP_REG #(10, REGBH, RESETBH) r_bh(CLKBH, CEBH, RSTBH, {SBH, BH}, bh);
	NX_DSP_REG #(9, REGCL, RESETCL) r_cl(CLKCL, CECL, RSTCL, CL, cl);
	NX_DSP_REG #(10, REGCH, RESETCH) r_ch(CLKCH, CECH, RSTCH, {SCH, CH}, ch);
	wire [17:0] a = {ah[8:0], al}, b = {bh[8:0], bl} + {ch[8:0], cl};
	wire [35:0] ax = {{18{ah[9] & a[17]}}, a}, bx = {{18{(bh[9] | ch[9]) & b[17]}}, b};
	wire [35:0] m = ax * bx;
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, m[17:0], Z0);
	NX_DSP_REG #(18, REGO1, RESETO1) r_o1(CLKO1, CEO1, RSTO1, m[35:18], Z1);
endmodule

module NX_MULTPREADD9X9(
	input [8:0] A, B, C, input SA, SB, SC,
	input CLKA, CEA, RSTA, CLKB, CEB, RSTB, CLKC, CEC, RSTC, CLKO0, CEO0, RSTO0,
	output [17:0] Z0
);
	parameter REGA = "BYPASS", REGB = "BYPASS", REGC = "BYPASS", REGO0 = "BYPASS", RESETA = "SYNC", RESETB = "SYNC", RESETC = "SYNC", RESETO0 = "SYNC";
	wire [9:0] a, b, c;
	NX_DSP_REG #(10, REGA, RESETA) r_a(CLKA, CEA, RSTA, {SA, A}, a);
	NX_DSP_REG #(10, REGB, RESETB) r_b(CLKB, CEB, RSTB, {SB, B}, b);
	NX_DSP_REG #(10, REGC, RESETC) r_c(CLKC, CEC, RSTC, {SC, C}, c);
	wire [8:0] s = b[8:0] + c[8:0];
	wire [17:0] m = {{9{a[9] & a[8]}}, a[8:0]} * {{9{(b[9] | c[9]) & s[8]}}, s};
	NX_DSP_REG #(18, REGO0, RESETO0) r_o0(CLKO0, CEO0, RSTO0, m, Z0);
endmodule

// NX_ACC54: the accumulator as nextpnr's pack_dsps sets it, function as Yosys' OXIDE_DSP_SIM (MULTADDSUB18X18, ACCUMODE MODE7) and MULTADDSUB9X9WIDE
// (MODE4). P is PP0..71, the four REG18 outputs of the lanes beside it. Each control has two register stages, set apart in the bitstream: C (CEC, RSTC);
// add/sub with the sign, load, and in MODE4 the 9 x 9 add/subs (CECTRL, RSTCTRL); carry in (CECIN, RSTCIN); then the output (CEO, RSTO).
// MODE7: Z = (LOAD ? C : Z) + CIN +/- P[35:0], the product sign-extended when SIGNEDI. MODE4: s0 = m0 +/- m1 (M9ADDSUB0), s1 = m2 +/- m3 (M9ADDSUB1),
// Z = (LOAD ? C : Z) + CIN +/- s1 (ADDSUB0) +/- s0 (ADDSUB1); CIN is not in Yosys' MODE4 model (see NX_MULTADDSUB9X9WIDE). The hard block's arithmetic is inferred from those models and the macro expansion, as above.
module NX_ACC54 #(parameter MODE = "MODE7", REGC1 = "BYPASS", REGC2 = "BYPASS", REGAS1 = "BYPASS", REGAS2 = "BYPASS", REGM9AS1 = "BYPASS", REGM9AS2 = "BYPASS",
	REGLD1 = "BYPASS", REGLD2 = "BYPASS", REGCIN1 = "BYPASS", REGCIN2 = "BYPASS", REGOUT = "BYPASS", RESET = "SYNC") (
	input [71:0] P, input [53:0] C, input CIN, LOAD, ADDSUB0, ADDSUB1, M9ADDSUB0, M9ADDSUB1, SIGNEDI,
	input CLK, CEC, RSTC, CECIN, RSTCIN, CECTRL, RSTCTRL, CEO, RSTO,
	output [53:0] Z
);
	wire [53:0] c1, c2;
	wire [2:0] as1, as2;
	wire [1:0] m91, m92;
	wire ld1, ld2, cin1, cin2;
	NX_DSP_REG #(54, REGC1, RESET) r_c1(CLK, CEC, RSTC, C, c1);
	NX_DSP_REG #(54, REGC2, RESET) r_c2(CLK, CEC, RSTC, c1, c2);
	NX_DSP_REG #(3, REGAS1, RESET) r_as1(CLK, CECTRL, RSTCTRL, {SIGNEDI, ADDSUB1, ADDSUB0}, as1);
	NX_DSP_REG #(3, REGAS2, RESET) r_as2(CLK, CECTRL, RSTCTRL, as1, as2);
	NX_DSP_REG #(2, REGM9AS1, RESET) r_m91(CLK, CECTRL, RSTCTRL, {M9ADDSUB1, M9ADDSUB0}, m91);
	NX_DSP_REG #(2, REGM9AS2, RESET) r_m92(CLK, CECTRL, RSTCTRL, m91, m92);
	NX_DSP_REG #(1, REGLD1, RESET) r_ld1(CLK, CECTRL, RSTCTRL, LOAD, ld1);
	NX_DSP_REG #(1, REGLD2, RESET) r_ld2(CLK, CECTRL, RSTCTRL, ld1, ld2);
	NX_DSP_REG #(1, REGCIN1, RESET) r_cin1(CLK, CECIN, RSTCIN, CIN, cin1);
	NX_DSP_REG #(1, REGCIN2, RESET) r_cin2(CLK, CECIN, RSTCIN, cin1, cin2);
	wire sg = as2[2];
	wire [53:0] op = ld2 ? c2 : Z;
	wire [53:0] d;
	generate
		if (MODE == "MODE4") begin
			wire [18:0] e0 = {sg & P[17], P[17:0]}, e1 = {sg & P[35], P[35:18]}, e2 = {sg & P[53], P[53:36]}, e3 = {sg & P[71], P[71:54]};
			wire [18:0] s0 = m92[0] ? e0 - e1 : e0 + e1, s1 = m92[1] ? e2 - e3 : e2 + e3;
			wire [53:0] x0 = {{35{sg & s0[18]}}, s0}, x1 = {{35{sg & s1[18]}}, s1};
			assign d = op + cin2 + (as2[0] ? -x1 : x1) + (as2[1] ? -x0 : x0);
		end else begin
			wire [53:0] m = {{18{sg & P[35]}}, P[35:0]};
			assign d = op + cin2 + (as2[0] ? -m : m);
		end
	endgenerate
	NX_DSP_REG #(54, REGOUT, RESET) r_z(CLK, CEO, RSTO, d, Z);
endmodule

// NX_MULTADDSUB18X18: an 18 x 18 lane (as NX_MULT18X18, its REG18 cells the pipeline register P0, P1) into NX_ACC54 in MODE7
module NX_MULTADDSUB18X18(
	input [8:0] AL, AH, BL, BH,
	input SAL, SAH, SBL, SBH,
	input CLKAL, CEAL, RSTAL, CLKAH, CEAH, RSTAH, CLKBL, CEBL, RSTBL, CLKBH, CEBH, RSTBH,
	input CLKP0, CEP0, RSTP0, CLKP1, CEP1, RSTP1,
	input [53:0] C, input CIN, LOAD, ADDSUB0, ADDSUB1, SIGNEDI,
	input CLK, CEC, RSTC, CECIN, RSTCIN, CECTRL, RSTCTRL, CEO, RSTO,
	output [35:0] Z0, output [17:0] Z1
);
	parameter REGAL = "BYPASS", REGAH = "BYPASS", REGBL = "BYPASS", REGBH = "BYPASS", REGP0 = "BYPASS", REGP1 = "BYPASS";
	parameter RESETAL = "SYNC", RESETAH = "SYNC", RESETBL = "SYNC", RESETBH = "SYNC", RESETP0 = "SYNC", RESETP1 = "SYNC";
	parameter REGC1 = "BYPASS", REGC2 = "BYPASS", REGAS1 = "BYPASS", REGAS2 = "BYPASS", REGLD1 = "BYPASS", REGLD2 = "BYPASS", REGCIN1 = "BYPASS", REGCIN2 = "BYPASS";
	parameter REGOUT = "BYPASS", RESETACC = "SYNC";
	wire [17:0] p0, p1;
	NX_MULT18X18 #(.REGAL(REGAL), .REGAH(REGAH), .REGBL(REGBL), .REGBH(REGBH), .REGO0(REGP0), .REGO1(REGP1), .RESETAL(RESETAL), .RESETAH(RESETAH),
		.RESETBL(RESETBL), .RESETBH(RESETBH), .RESETO0(RESETP0), .RESETO1(RESETP1)) m(.AL(AL), .AH(AH), .BL(BL), .BH(BH), .SAL(SAL), .SAH(SAH), .SBL(SBL), .SBH(SBH),
		.CLKAL(CLKAL), .CEAL(CEAL), .RSTAL(RSTAL), .CLKAH(CLKAH), .CEAH(CEAH), .RSTAH(RSTAH), .CLKBL(CLKBL), .CEBL(CEBL), .RSTBL(RSTBL), .CLKBH(CLKBH), .CEBH(CEBH),
		.RSTBH(RSTBH), .CLKO0(CLKP0), .CEO0(CEP0), .RSTO0(RSTP0), .CLKO1(CLKP1), .CEO1(CEP1), .RSTO1(RSTP1), .Z0(p0), .Z1(p1));
	NX_ACC54 #(.MODE("MODE7"), .REGC1(REGC1), .REGC2(REGC2), .REGAS1(REGAS1), .REGAS2(REGAS2), .REGLD1(REGLD1), .REGLD2(REGLD2), .REGCIN1(REGCIN1),
		.REGCIN2(REGCIN2), .REGOUT(REGOUT), .RESET(RESETACC)) acc(.P({36'b0, p1, p0}), .C(C), .CIN(CIN), .LOAD(LOAD), .ADDSUB0(ADDSUB0), .ADDSUB1(ADDSUB1),
		.M9ADDSUB0(1'b0), .M9ADDSUB1(1'b0), .SIGNEDI(SIGNEDI), .CLK(CLK), .CEC(CEC), .RSTC(RSTC), .CECIN(CECIN), .RSTCIN(RSTCIN), .CECTRL(CECTRL),
		.RSTCTRL(RSTCTRL), .CEO(CEO), .RSTO(RSTO), .Z({Z1, Z0}));
endmodule

// NX_MULTADDSUB9X9WIDE: four 9 x 9 products (as NX_MULT9X9: product i on half i % 2 of lane i / 2 beside the ACC54, its REG18 the pipeline register Pi)
// into NX_ACC54 in MODE4. With the carry in, which the macro has not: its pin shares a CIB wire nextpnr may route a C bit to (tools/nexus_vlog.py, ACC_MODE)
module NX_MULTADDSUB9X9WIDE(
	input [8:0] A0, B0, A1, B1, A2, B2, A3, B3,
	input SA0, SB0, SA1, SB1, SA2, SB2, SA3, SB3,
	input CLKA0, CEA0, RSTA0, CLKB0, CEB0, RSTB0, CLKA1, CEA1, RSTA1, CLKB1, CEB1, RSTB1,
	input CLKA2, CEA2, RSTA2, CLKB2, CEB2, RSTB2, CLKA3, CEA3, RSTA3, CLKB3, CEB3, RSTB3,
	input CLKP0, CEP0, RSTP0, CLKP1, CEP1, RSTP1, CLKP2, CEP2, RSTP2, CLKP3, CEP3, RSTP3,
	input [53:0] C, input CIN, LOAD, ADDSUB0, ADDSUB1, M9ADDSUB0, M9ADDSUB1, SIGNEDI,
	input CLK, CEC, RSTC, CECIN, RSTCIN, CECTRL, RSTCTRL, CEO, RSTO,
	output [35:0] Z0, output [17:0] Z1
);
	parameter REGA0 = "BYPASS", REGB0 = "BYPASS", REGA1 = "BYPASS", REGB1 = "BYPASS", REGA2 = "BYPASS", REGB2 = "BYPASS", REGA3 = "BYPASS", REGB3 = "BYPASS";
	parameter RESETA0 = "SYNC", RESETB0 = "SYNC", RESETA1 = "SYNC", RESETB1 = "SYNC", RESETA2 = "SYNC", RESETB2 = "SYNC", RESETA3 = "SYNC", RESETB3 = "SYNC";
	parameter REGP0 = "BYPASS", REGP1 = "BYPASS", REGP2 = "BYPASS", REGP3 = "BYPASS", RESETP0 = "SYNC", RESETP1 = "SYNC", RESETP2 = "SYNC", RESETP3 = "SYNC";
	parameter REGC1 = "BYPASS", REGC2 = "BYPASS", REGAS1 = "BYPASS", REGAS2 = "BYPASS", REGM9AS1 = "BYPASS", REGM9AS2 = "BYPASS", REGLD1 = "BYPASS", REGLD2 = "BYPASS";
	parameter REGCIN1 = "BYPASS", REGCIN2 = "BYPASS", REGOUT = "BYPASS", RESETACC = "SYNC";
	wire [17:0] p0, p1, p2, p3;
	NX_MULT9X9 #(.REGA(REGA0), .REGB(REGB0), .REGO0(REGP0), .RESETA(RESETA0), .RESETB(RESETB0), .RESETO0(RESETP0)) m0(A0, B0, SA0, SB0,
		CLKA0, CEA0, RSTA0, CLKB0, CEB0, RSTB0, CLKP0, CEP0, RSTP0, p0);
	NX_MULT9X9 #(.REGA(REGA1), .REGB(REGB1), .REGO0(REGP1), .RESETA(RESETA1), .RESETB(RESETB1), .RESETO0(RESETP1)) m1(A1, B1, SA1, SB1,
		CLKA1, CEA1, RSTA1, CLKB1, CEB1, RSTB1, CLKP1, CEP1, RSTP1, p1);
	NX_MULT9X9 #(.REGA(REGA2), .REGB(REGB2), .REGO0(REGP2), .RESETA(RESETA2), .RESETB(RESETB2), .RESETO0(RESETP2)) m2(A2, B2, SA2, SB2,
		CLKA2, CEA2, RSTA2, CLKB2, CEB2, RSTB2, CLKP2, CEP2, RSTP2, p2);
	NX_MULT9X9 #(.REGA(REGA3), .REGB(REGB3), .REGO0(REGP3), .RESETA(RESETA3), .RESETB(RESETB3), .RESETO0(RESETP3)) m3(A3, B3, SA3, SB3,
		CLKA3, CEA3, RSTA3, CLKB3, CEB3, RSTB3, CLKP3, CEP3, RSTP3, p3);
	NX_ACC54 #(.MODE("MODE4"), .REGC1(REGC1), .REGC2(REGC2), .REGAS1(REGAS1), .REGAS2(REGAS2), .REGM9AS1(REGM9AS1), .REGM9AS2(REGM9AS2), .REGLD1(REGLD1),
		.REGLD2(REGLD2), .REGCIN1(REGCIN1), .REGCIN2(REGCIN2), .REGOUT(REGOUT), .RESET(RESETACC)) acc(.P({p3, p2, p1, p0}), .C(C), .CIN(CIN), .LOAD(LOAD), .ADDSUB0(ADDSUB0), .ADDSUB1(ADDSUB1),
		.M9ADDSUB0(M9ADDSUB0), .M9ADDSUB1(M9ADDSUB1), .SIGNEDI(SIGNEDI), .CLK(CLK), .CEC(CEC), .RSTC(RSTC), .CECIN(CECIN), .RSTCIN(RSTCIN), .CECTRL(CECTRL),
		.RSTCTRL(RSTCTRL), .CEO(CEO), .RSTO(RSTO), .Z({Z1, Z0}));
endmodule

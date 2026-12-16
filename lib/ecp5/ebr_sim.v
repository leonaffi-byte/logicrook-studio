// ECP5_EBR simulation model (ISC): the block RAM of netlists decompiled by tools/ecp_vlog_run.py, which sets every
// parameter by defparam from the configuration (MODE DP16KD or PDPW16KD, widths, write and output register modes,
// signal inversions, chip-select decode, initial contents INITFILE, and the constants the CIB ties to unrouted inputs:
// TIE_MASK / TIE_VAL, bit order as EBR_IN in ecp_vlog_run.py). Behaviour as Yosys maps memories onto DP16KD
// (techlibs/ecp5/brams.txt, brams_map.v): synchronous read and write; a port writing: NORMAL keeps the output, WRITETHROUGH
// shows the new data, READBEFOREWRITE the old; reset clears the output and the output register, not gated by the clock
// enable (SYNC: on the clock, no write in that cycle; ASYNC: at once, writes go on); the outputs start at zero. REGMODE
// OUTREG adds a register clocked with OCE. Memory: 2048 9-bit words; x36 / x18 use 4 / 2 consecutive words (byte
// enables AD[3:0] / AD[1:0], address AD[13:5] / AD[13:4]), x9 one (AD[13:3]); x4 / x2 / x1 the 8 data bits of a word, not its
// 9th bit (AD[13:2] / AD[13:1] / AD[13:0]). PDP x36: the word is {DIB, DIA} on the write side, {DOB, DOA} on the read side,
// as Lattice's own tools build an inferred 512 x 36 memory (internal cross-check, results/ecp5-coverage.md "x36 block
// RAM"); a PDPW16KD instance's DO[17:0] are DOB, so they return DI[35:18]. One word used by both ports in a cycle has no
// behaviour in brams.txt: a read gets X, a word written twice becomes X, so the check fails if a design depends on it. The
// rest is Yosys's and nextpnr's convention (results/ecp5-verify.md), not a measurement on a chip.
// Collision checks compare $time. Without a local timescale Icarus can
// round all edges of a nanosecond testbench to the same second.
`timescale 1ps/1ps
module ECP5_EBR(
	input DIA0, DIA1, DIA2, DIA3, DIA4, DIA5, DIA6, DIA7, DIA8, DIA9, DIA10, DIA11, DIA12, DIA13, DIA14, DIA15, DIA16, DIA17,
	input DIB0, DIB1, DIB2, DIB3, DIB4, DIB5, DIB6, DIB7, DIB8, DIB9, DIB10, DIB11, DIB12, DIB13, DIB14, DIB15, DIB16, DIB17,
	input ADA0, ADA1, ADA2, ADA3, ADA4, ADA5, ADA6, ADA7, ADA8, ADA9, ADA10, ADA11, ADA12, ADA13,
	input ADB0, ADB1, ADB2, ADB3, ADB4, ADB5, ADB6, ADB7, ADB8, ADB9, ADB10, ADB11, ADB12, ADB13,
	input CEA, OCEA, CLKA, WEA, RSTA, CEB, OCEB, CLKB, WEB, RSTB, CSA0, CSA1, CSA2, CSB0, CSB1, CSB2,
	output DOA0, DOA1, DOA2, DOA3, DOA4, DOA5, DOA6, DOA7, DOA8, DOA9, DOA10, DOA11, DOA12, DOA13, DOA14, DOA15, DOA16, DOA17,
	output DOB0, DOB1, DOB2, DOB3, DOB4, DOB5, DOB6, DOB7, DOB8, DOB9, DOB10, DOB11, DOB12, DOB13, DOB14, DOB15, DOB16, DOB17
);
	parameter MODE = "DP16KD";
	parameter DATA_WIDTH_A = "18";
	parameter DATA_WIDTH_B = "18";
	parameter DATA_WIDTH_R = "36";
	parameter WRITEMODE_A = "NORMAL";
	parameter WRITEMODE_B = "NORMAL";
	parameter REGMODE_A = "NOREG";
	parameter REGMODE_B = "NOREG";
	parameter RESETMODE = "SYNC";
	parameter CLKAMUX = "CLKA", CLKBMUX = "CLKB", RSTAMUX = "RSTA", RSTBMUX = "RSTB", WEAMUX = "WEA", WEBMUX = "WEB";
	parameter CEAMUX = "CEA", CEBMUX = "CEB", OCEAMUX = "OCEA", OCEBMUX = "OCEB";
	parameter [2:0] CSDECODE_A = 3'd0;
	parameter [2:0] CSDECODE_B = 3'd0;
	parameter INITFILE = "";
	parameter [79:0] TIE_MASK = 0;
	parameter [79:0] TIE_VAL = 0;
	// Native netlists carry the 2048 decoded words inline. File-based
	// bitstream simulations can still override them with INITFILE.
	parameter [18431:0] INIT_DATA = 0;

	// raw pins in EBR_IN order, CIB constants applied
	wire [79:0] raw = {CSB2, CSB1, CSB0, CSA2, CSA1, CSA0, RSTB, WEB, CLKB, OCEB, CEB, RSTA, WEA, CLKA, OCEA, CEA,
		ADB13, ADB12, ADB11, ADB10, ADB9, ADB8, ADB7, ADB6, ADB5, ADB4, ADB3, ADB2, ADB1, ADB0,
		ADA13, ADA12, ADA11, ADA10, ADA9, ADA8, ADA7, ADA6, ADA5, ADA4, ADA3, ADA2, ADA1, ADA0,
		DIB17, DIB16, DIB15, DIB14, DIB13, DIB12, DIB11, DIB10, DIB9, DIB8, DIB7, DIB6, DIB5, DIB4, DIB3, DIB2, DIB1, DIB0,
		DIA17, DIA16, DIA15, DIA14, DIA13, DIA12, DIA11, DIA10, DIA9, DIA8, DIA7, DIA6, DIA5, DIA4, DIA3, DIA2, DIA1, DIA0};
	wire [79:0] p = (raw & ~TIE_MASK) | (TIE_VAL & TIE_MASK);
	wire [17:0] dia = p[17:0], dib = p[35:18];
	wire [13:0] ada = p[49:36], adb = p[63:50];
	function m(input v, input [8*8-1:0] mux);	// inversion mux of a control input
		m = mux == "INV" ? ~v : mux == "1" ? 1'b1 : mux == "0" ? 1'b0 : v;
	endfunction
	wire cea = m(p[64], CEAMUX), ocea = m(p[65], OCEAMUX), clka = m(p[66], CLKAMUX), wea = m(p[67], WEAMUX), rsta = m(p[68], RSTAMUX);
	wire ceb = m(p[69], CEBMUX), oceb = m(p[70], OCEBMUX), clkb = m(p[71], CLKBMUX), web = m(p[72], WEBMUX), rstb = m(p[73], RSTBMUX);
	wire ena = cea && p[76:74] == CSDECODE_A, enb = ceb && p[79:77] == CSDECODE_B;

	reg [8:0] mem [0:2047];
	integer i;
	initial begin
		for (i = 0; i < 2048; i = i + 1) mem[i] = INIT_DATA[9*i +: 9];
		if (INITFILE != "") $readmemh(INITFILE, mem);
	end
	function integer width(input [8*2-1:0] s);
		width = s == "36" ? 36 : s == "18" ? 18 : s == " 9" || s == "9" ? 9 : s == " 4" || s == "4" ? 4 : s == " 2" || s == "2" ? 2 : 1;
	endfunction
	localparam PDP = MODE == "PDPW16KD";
	localparam WA = PDP ? 36 : width(DATA_WIDTH_A), WB = PDP ? width(DATA_WIDTH_R) : width(DATA_WIDTH_B);
	localparam ASYNC = RESETMODE == "ASYNC";

	// read of w bits (w = 36, 18, 9, 4, 2, 1) at address ad
	function [35:0] rd(input integer w, input [13:0] ad);
		integer k, l;
		begin
			rd = 0;
			if (w == 36) rd = {mem[{ad[13:5], 2'd3}], mem[{ad[13:5], 2'd2}], mem[{ad[13:5], 2'd1}], mem[{ad[13:5], 2'd0}]};
			else if (w == 18) rd = {mem[{ad[13:4], 1'b1}], mem[{ad[13:4], 1'b0}]};
			else if (w == 9) rd = mem[ad[13:3]];
			else for (k = 0; k < w; k = k + 1) begin
				l = (ad >> (w == 4 ? 2 : w == 2 ? 1 : 0)) * w + k;
				rd[k] = mem[l / 8][l % 8];
			end
		end
	endfunction
	// the same word after a write of d (byte enables at x36, x18)
	function [35:0] merged(input integer w, input [13:0] ad, input [35:0] d);
		integer k;
		begin
			merged = d;
			if (w == 36 || w == 18) begin
				merged = rd(w, ad);
				for (k = 0; k < w / 9; k = k + 1) if (ad[k]) merged[9 * k +: 9] = d[9 * k +: 9];
			end
		end
	endfunction
	task wr(input integer w, input [13:0] ad, input [35:0] d);
		begin
			if (w == 36) begin
				if (ad[0]) mem[{ad[13:5], 2'd0}] <= d[8:0];
				if (ad[1]) mem[{ad[13:5], 2'd1}] <= d[17:9];
				if (ad[2]) mem[{ad[13:5], 2'd2}] <= d[26:18];
				if (ad[3]) mem[{ad[13:5], 2'd3}] <= d[35:27];
			end else if (w == 18) begin
				if (ad[0]) mem[{ad[13:4], 1'b0}] <= d[8:0];
				if (ad[1]) mem[{ad[13:4], 1'b1}] <= d[17:9];
			end else if (w == 9) mem[ad[13:3]] <= d[8:0];
			else if (w == 4) mem[ad[13:3]][{ad[2], 2'b00} +: 4] <= d[3:0];
			else if (w == 2) mem[ad[13:3]][{ad[2:1], 1'b0} +: 2] <= d[1:0];
			else mem[ad[13:3]][ad[2:0]] <= d[0];
		end
	endtask
	task wrx(input integer w, input [13:0] ad);	// a word written by both ports
		integer b0, b1;
		begin
			b0 = lo(w, ad) / 9;
			b1 = (hi(w, ad) - 1) / 9;
			mem[b0] <= 9'bx;
			if (b1 >= b0 + 1) mem[b0 + 1] <= 9'bx;
			if (b1 >= b0 + 2) mem[b0 + 2] <= 9'bx;
			if (b1 >= b0 + 3) mem[b0 + 3] <= 9'bx;
		end
	endtask
	// the bits an access touches, as a range of bit positions: 9 per word
	function integer lo(input integer w, input [13:0] ad);
		integer l;
		begin
			l = (ad >> (w == 4 ? 2 : w == 2 ? 1 : 0)) * w;
			lo = w == 36 ? {ad[13:5], 2'd0} * 9 : w == 18 ? {ad[13:4], 1'b0} * 9 : w == 9 ? ad[13:3] * 9 : (l / 8) * 9 + l % 8;
		end
	endfunction
	function integer hi(input integer w, input [13:0] ad);
		hi = lo(w, ad) + w;
	endfunction

	wire [35:0] wda = PDP ? {dib, dia} : {18'd0, dia}, wdb = {18'd0, dib};
	wire sa = !ASYNC && rsta, sb = !ASYNC && rstb;	// a synchronous reset blocks the write
	wire wra = ena && (PDP ? |ada[3:0] : wea && !sa), wrb = enb && !sb && !PDP && web;	// PDP: a write needs a byte enable
	wire rda = ena && !PDP, rdb = enb;
	time twa = -1, twb = -1, tra = -1, trb = -1;
	wire xab = hi(WA, ada) > lo(WB, adb) && hi(WB, adb) > lo(WA, ada);	// the ports touch the same bits
	reg [35:0] qa = 0, qb = 0, ra = 0, rb = 0;	// output latches, output registers
	wire arsta = ASYNC && rsta, arstb = ASYNC && rstb;
	always @(posedge clka) begin
		if (wra) begin
			wr(WA, ada, wda);
			if (twb == $time && xab) wrx(WA, ada);
			if (trb == $time && xab) qb <= 36'bx;
			twa = $time;
		end
	end
	always @(posedge clkb) begin
		if (wrb) begin
			wr(WB, adb, wdb);
			if (twa == $time && xab) wrx(WB, adb);
			if (tra == $time && xab) qa <= 36'bx;
			twb = $time;
		end
	end
	always @(posedge clka or posedge arsta)
		if (arsta || sa) begin qa <= 0; ra <= 0; end
		else if (!rsta) begin
			if (rda) begin
				if (wra) begin
					if (WRITEMODE_A == "READBEFOREWRITE") begin
						qa <= twb == $time && xab ? 36'bx : rd(WA, ada);
						tra = $time;
					end
					if (WRITEMODE_A == "WRITETHROUGH") qa <= merged(WA, ada, wda);
				end else begin
					qa <= twb == $time && xab ? 36'bx : rd(WA, ada);
					tra = $time;
				end
			end
			if (ocea) ra <= qa;
		end
	always @(posedge clkb or posedge arstb)
		if (arstb || sb) begin qb <= 0; rb <= 0; end
		else if (!rstb) begin
			if (rdb) begin
				if (wrb) begin
					if (WRITEMODE_B == "READBEFOREWRITE") begin
						qb <= twa == $time && xab ? 36'bx : rd(WB, adb);
						trb = $time;
					end
					if (WRITEMODE_B == "WRITETHROUGH") qb <= merged(WB, adb, wdb);
				end else begin
					qb <= twa == $time && xab ? 36'bx : rd(WB, adb);
					trb = $time;
				end
			end
			if (oceb) rb <= qb;
		end
	wire [35:0] oa = REGMODE_A == "OUTREG" ? ra : qa, ob = REGMODE_B == "OUTREG" ? rb : qb;
	// PDP: a 36-bit read is {DOB, DOA}, narrower reads come out on DOB
	wire [17:0] doa = PDP ? (WB == 36 ? ob[17:0] : 18'd0) : oa[17:0];
	wire [17:0] dob = PDP ? (WB == 36 ? ob[35:18] : ob[17:0]) : ob[17:0];
	assign {DOA17, DOA16, DOA15, DOA14, DOA13, DOA12, DOA11, DOA10, DOA9, DOA8, DOA7, DOA6, DOA5, DOA4, DOA3, DOA2, DOA1, DOA0} = doa;
	assign {DOB17, DOB16, DOB15, DOB14, DOB13, DOB12, DOB11, DOB10, DOB9, DOB8, DOB7, DOB6, DOB5, DOB4, DOB3, DOB2, DOB1, DOB0} = dob;
endmodule

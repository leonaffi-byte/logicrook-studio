// MACHXO_EBR simulation model (ISC): the block RAM of netlists decompiled by tools/machxo_vlog.py, which sets every
// parameter by defparam from the configuration (MODE DP8KC or PDPW8KC, widths, write and output register modes, signal
// inversions, initial contents INITFILE). Behaviour as Yosys maps memories onto DP8KC (techlibs/lattice/brams_8kc.txt,
// brams_map_8kc.v): synchronous read and write, NORMAL keeps the output on a write, WRITETHROUGH shows the new data,
// READBEFOREWRITE the old; reset clears the output (SYNC: on the clock, ungated, no write; ASYNC: at once); the
// outputs start at zero. Memory: 1024 9-bit words. x18 (PDPW8KC only) uses 2 consecutive words: write {DIB, DIA} with byte
// enables ADA[1:0], read {DOB, DOA}; narrower PDP reads come out on DOB. x9 one word; x4 / x2 / x1 use the 8 data bits of
// each word (no parity); DP8KC's narrow ports use the primitive's pins: x4 DI[3:0], x2 DI[5], DI[2], x1 DI[1]; outputs
// from DO[0] up. An unrouted input reads 0 (constants are routed from a LUT by nextpnr on these parts).
module MACHXO_EBR(
	input tri0 DIA0, DIA1, DIA2, DIA3, DIA4, DIA5, DIA6, DIA7, DIA8, DIB0, DIB1, DIB2, DIB3, DIB4, DIB5, DIB6, DIB7, DIB8,
	input tri0 ADA0, ADA1, ADA2, ADA3, ADA4, ADA5, ADA6, ADA7, ADA8, ADA9, ADA10, ADA11, ADA12,
	input tri0 ADB0, ADB1, ADB2, ADB3, ADB4, ADB5, ADB6, ADB7, ADB8, ADB9, ADB10, ADB11, ADB12,
	input tri0 CEA, OCEA, CLKA, WEA, RSTA, CEB, CLKB, WEB, RSTB,
	input tri OCEB, CSA0, CSA1, CSA2, CSB0, CSB1, CSB2,	// unrouted: z (FIFO8KB: a chip select then matches its decode, OCEB reads 1; else 0)
	output DOA0, DOA1, DOA2, DOA3, DOA4, DOA5, DOA6, DOA7, DOA8, DOB0, DOB1, DOB2, DOB3, DOB4, DOB5, DOB6, DOB7, DOB8,
	output AE, AF, EF, FF
);
	parameter MODE = "DP8KC";
	parameter DATA_WIDTH_A = "9";
	parameter DATA_WIDTH_B = "9";
	parameter DATA_WIDTH_R = "18";
	parameter WRITEMODE_A = "NORMAL";
	parameter WRITEMODE_B = "NORMAL";
	parameter REGMODE_A = "NOREG";
	parameter REGMODE_B = "NOREG";
	parameter RESETMODE = "SYNC";
	parameter CLKAMUX = "CLKA", CLKBMUX = "CLKB", RSTAMUX = "RSTA", RSTBMUX = "RSTB", WEAMUX = "WEA", WEBMUX = "WEB";
	parameter CEAMUX = "CEA", CEBMUX = "CEB", OCEAMUX = "OCEA", OCEBMUX = "OCEB";
	parameter INITFILE = "";
	// chip select decode ("0b<CS2><CS1><CS0>"; DP8KC, PDPW8KC): a port reads and writes only while its chip selects equal it. An unrouted
	// chip select reads 0
	parameter CSDECODE_A = "0b000", CSDECODE_B = "0b000";
	// contents as the primitive's parameters (lib/machxo/prims_sim.v's DP8KC, SP8KC, PDPW8KC): 32 x 320 bits, each 16 groups of
	// 20 bits holding two 9-bit words and 2 unused bits, INITVAL_00's low group first (nextpnr's and the vendor flow's order)
	parameter INITVAL_00 = "0x00", INITVAL_01 = "0x00", INITVAL_02 = "0x00", INITVAL_03 = "0x00", INITVAL_04 = "0x00", INITVAL_05 = "0x00", INITVAL_06 = "0x00", INITVAL_07 = "0x00",
		INITVAL_08 = "0x00", INITVAL_09 = "0x00", INITVAL_0A = "0x00", INITVAL_0B = "0x00", INITVAL_0C = "0x00", INITVAL_0D = "0x00", INITVAL_0E = "0x00", INITVAL_0F = "0x00",
		INITVAL_10 = "0x00", INITVAL_11 = "0x00", INITVAL_12 = "0x00", INITVAL_13 = "0x00", INITVAL_14 = "0x00", INITVAL_15 = "0x00", INITVAL_16 = "0x00", INITVAL_17 = "0x00",
		INITVAL_18 = "0x00", INITVAL_19 = "0x00", INITVAL_1A = "0x00", INITVAL_1B = "0x00", INITVAL_1C = "0x00", INITVAL_1D = "0x00", INITVAL_1E = "0x00", INITVAL_1F = "0x00";
	// FIFO8KB (MODE FIFO8KB): lib/machxo/prims_sim.v's MACHXO_FIFO_CORE on the pins the vendor flow gives the FIFO's ports (its probes;
	// nextpnr patch 0014): DI0-8 on DIA, DI9-17 on DIB, DO0-8 on DOB, DO9-17 on DOA, CSW / CSR on CSA0-1 / CSB0-1, FULLI / EMPTYI on CSA2 /
	// CSB2, CLKW / CLKR on CLKA / CLKB, WE / RE on CEA / CEB, ORE on OCEB, RST / RPRST on RSTA / RSTB, AEF / AFF on AE / AF. Constant
	// controls stay unrouted: a chip select then matches its decode, ORE is 1, FULLI / EMPTYI / RPRST are 0
	parameter DATA_WIDTH_W = "18";
	parameter CSDECODE_W = "0b11", CSDECODE_R = "0b11", FULLIMUX = "FULLI", EMPTYIMUX = "EMPTYI";
	parameter AEPOINTER = "0b00000000000000", AFPOINTER = "0b00000000000000", FULLPOINTER = "0b00000000000000";

	function m(input v, input [8*8-1:0] mux);	// inversion mux of a control input
		m = mux == "INV" ? ~v : mux == "1" ? 1'b1 : mux == "0" ? 1'b0 : v;
	endfunction
	wire [8:0] dia = {DIA8, DIA7, DIA6, DIA5, DIA4, DIA3, DIA2, DIA1, DIA0};
	wire [8:0] dib = {DIB8, DIB7, DIB6, DIB5, DIB4, DIB3, DIB2, DIB1, DIB0};
	wire [12:0] ada = {ADA12, ADA11, ADA10, ADA9, ADA8, ADA7, ADA6, ADA5, ADA4, ADA3, ADA2, ADA1, ADA0};
	wire [12:0] adb = {ADB12, ADB11, ADB10, ADB9, ADB8, ADB7, ADB6, ADB5, ADB4, ADB3, ADB2, ADB1, ADB0};
	wire cea = m(CEA, CEAMUX), ocea = m(OCEA, OCEAMUX), clka = m(CLKA, CLKAMUX), wea = m(WEA, WEAMUX), rsta = m(RSTA, RSTAMUX);
	localparam FIFO = MODE == "FIFO8KB";
	wire oceb_p = OCEB === 1'bz ? FIFO : OCEB;
	wire ceb = m(CEB, CEBMUX), oceb = m(oceb_p, OCEBMUX), clkb = m(CLKB, CLKBMUX), web = m(WEB, WEBMUX), rstb = m(RSTB, RSTBMUX);

	reg [8:0] mem [0:1023];
	integer i;
	initial begin
		for (i = 0; i < 1024; i = i + 1) mem[i] = 0;
		if (INITFILE != "") $readmemh(INITFILE, mem);
		for (i = 0; i < 32; i = i + 1) init_row(i, iv(i == 0 ? INITVAL_00 : i == 1 ? INITVAL_01 : i == 2 ? INITVAL_02 : i == 3 ? INITVAL_03 :
			i == 4 ? INITVAL_04 : i == 5 ? INITVAL_05 : i == 6 ? INITVAL_06 : i == 7 ? INITVAL_07 : i == 8 ? INITVAL_08 : i == 9 ? INITVAL_09 :
			i == 10 ? INITVAL_0A : i == 11 ? INITVAL_0B : i == 12 ? INITVAL_0C : i == 13 ? INITVAL_0D : i == 14 ? INITVAL_0E :
			i == 15 ? INITVAL_0F : i == 16 ? INITVAL_10 : i == 17 ? INITVAL_11 : i == 18 ? INITVAL_12 : i == 19 ? INITVAL_13 :
			i == 20 ? INITVAL_14 : i == 21 ? INITVAL_15 : i == 22 ? INITVAL_16 : i == 23 ? INITVAL_17 : i == 24 ? INITVAL_18 :
			i == 25 ? INITVAL_19 : i == 26 ? INITVAL_1A : i == 27 ? INITVAL_1B : i == 28 ? INITVAL_1C : i == 29 ? INITVAL_1D :
			i == 30 ? INITVAL_1E : INITVAL_1F));
	end
	// an INITVAL parameter: "0x" and up to 80 hex digits, or a 320-bit number
	function [319:0] iv(input [8*82-1:0] s);
		integer k, n;
		reg [7:0] c;
		reg stop, num;
		begin
			iv = 0; n = 0; stop = 0; num = 0;
			for (k = 0; k < 82; k = k + 1) begin
				c = s[8*k +: 8];
				if (!stop && !num) begin
					if (c >= "0" && c <= "9" && n < 80) begin iv[4*n +: 4] = c - "0"; n = n + 1; end
					else if (c >= "A" && c <= "F" && n < 80) begin iv[4*n +: 4] = c - "A" + 10; n = n + 1; end
					else if (c >= "a" && c <= "f" && n < 80) begin iv[4*n +: 4] = c - "a" + 10; n = n + 1; end
					else if (c == "x" || c == "X") stop = 1;
					else num = 1;
				end
			end
			if (num) iv = s[319:0];
		end
	endfunction
	task init_row(input integer r, input [319:0] v);
		integer j, k;
		for (j = 0; j < 16; j = j + 1)
			for (k = 0; k < 18; k = k + 1)
				if (v[20 * j + k]) mem[r * 32 + j * 2 + k / 9][k % 9] = 1'b1;
	endtask
	function integer width(input [8*2-1:0] s);
		width = s == "18" ? 18 : s == " 9" || s == "9" ? 9 : s == " 4" || s == "4" ? 4 : s == " 2" || s == "2" ? 2 : 1;
	endfunction
	localparam PDP = MODE == "PDPW8KC";
	localparam WA = PDP ? 18 : width(DATA_WIDTH_A), WB = PDP ? width(DATA_WIDTH_R) : width(DATA_WIDTH_B);

	// read of w bits (w = 18, 9, 4, 2, 1) at address ad, low bits first
	function [17:0] rd(input integer w, input [12:0] ad);
		integer k, l;
		begin
			rd = 0;
			if (w == 18) rd = {mem[{ad[12:4], 1'b1}], mem[{ad[12:4], 1'b0}]};
			else if (w == 9) rd = mem[ad[12:3]];
			else for (k = 0; k < w; k = k + 1) begin
				l = (ad >> (w == 4 ? 2 : w == 2 ? 1 : 0)) * w + k;
				rd[k] = mem[l / 8][l % 8];
			end
		end
	endfunction
	// write of a DP8KC port from its data pins
	task wr(input integer w, input [12:0] ad, input [8:0] d);
		integer k, l;
		reg [3:0] x;
		begin
			x = w == 1 ? {3'b0, d[1]} : w == 2 ? {2'b0, d[5], d[2]} : d[3:0];
			if (w == 9) mem[ad[12:3]] = d;
			else for (k = 0; k < w; k = k + 1) begin
				l = (ad >> (w == 4 ? 2 : w == 2 ? 1 : 0)) * w + k;
				mem[l / 8][l % 8] = x[k];
			end
		end
	endtask

	reg [17:0] qa = 0, qb = 0, ra = 0, rb = 0;	// output latches, output registers
	function [2:0] dec(input [8*5-1:0] s);	// "0b<CS2><CS1><CS0>"
		dec = {s[23:16] == "1", s[15:8] == "1", s[7:0] == "1"};
	endfunction
	wire sela = FIFO || {CSA2 === 1'b1, CSA1 === 1'b1, CSA0 === 1'b1} == dec(CSDECODE_A);
	wire selb = FIFO || {CSB2 === 1'b1, CSB1 === 1'b1, CSB0 === 1'b1} == dec(CSDECODE_B);
	localparam ASYNC = RESETMODE == "ASYNC";
	wire arsta = ASYNC && rsta, arstb = ASYNC && rstb;
	always @(posedge clka or posedge arsta)
		if (arsta || rsta) begin qa <= 0; ra <= 0; end
		else begin
			if (cea && sela) begin
				if (PDP) begin	// x18 write port, byte enables on ADA[1:0]
					if (ada[0]) mem[{ada[12:4], 1'b0}] = dia;
					if (ada[1]) mem[{ada[12:4], 1'b1}] = dib;
				end else if (wea) begin
					if (WRITEMODE_A == "READBEFOREWRITE") qa <= rd(WA, ada);
					wr(WA, ada, dia);
					if (WRITEMODE_A == "WRITETHROUGH") qa <= rd(WA, ada);
				end else qa <= rd(WA, ada);
			end
			if (ocea) ra <= qa;
		end
	always @(posedge clkb or posedge arstb)
		if (arstb || rstb) begin qb <= 0; rb <= 0; end
		else begin
			if (ceb && selb) begin
				if (!PDP && web) begin
					if (WRITEMODE_B == "READBEFOREWRITE") qb <= rd(WB, adb);
					wr(WB, adb, dib);
					if (WRITEMODE_B == "WRITETHROUGH") qb <= rd(WB, adb);
				end else qb <= rd(WB, adb);
			end
			if (oceb) rb <= qb;
		end
	wire [17:0] oa = REGMODE_A == "OUTREG" ? ra : qa, ob = REGMODE_B == "OUTREG" ? rb : qb;
	// PDP: a x18 read is {DOB, DOA}, narrower reads come out on DOB
	wire [8:0] doa = PDP ? (WB == 18 ? ob[8:0] : 9'd0) : oa[8:0];
	wire [8:0] dob = PDP ? (WB == 18 ? ob[17:9] : ob[8:0]) : ob[8:0];
	wire [17:0] fdo;
	wire fae, faf, fef, fff;
	generate if (FIFO) begin: fifo
		MACHXO_FIFO_CORE #(.DATA_WIDTH_W(width(DATA_WIDTH_W)), .DATA_WIDTH_R(width(DATA_WIDTH_R)), .REGMODE(REGMODE_B), .CSDECODE_W(CSDECODE_W),
			.CSDECODE_R(CSDECODE_R), .AEPOINTER(AEPOINTER), .AFPOINTER(AFPOINTER), .FULLPOINTER(FULLPOINTER), .FULLIMUX(FULLIMUX), .EMPTYIMUX(EMPTYIMUX)) f (
			.DI({dib, dia}), .CSW({CSA1, CSA0}), .CSR({CSB1, CSB0}), .WE(cea), .RE(ceb), .ORE(oceb), .CLKW(clka), .CLKR(clkb), .RST(rsta),
			.RPRST(rstb), .FULLI(CSA2), .EMPTYI(CSB2), .DO(fdo), .EF(fef), .AEF(fae), .AFF(faf), .FF(fff));
	end endgenerate
	assign {DOA8, DOA7, DOA6, DOA5, DOA4, DOA3, DOA2, DOA1, DOA0} = FIFO ? fdo[17:9] : doa;
	assign {DOB8, DOB7, DOB6, DOB5, DOB4, DOB3, DOB2, DOB1, DOB0} = FIFO ? fdo[8:0] : dob;
	assign {AE, AF, EF, FF} = FIFO ? {fae, faf, fef, fff} : 4'bx;
endmodule

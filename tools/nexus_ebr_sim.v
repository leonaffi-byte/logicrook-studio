// NX_EBR (and NX_LRAM, large RAM, at the end): block RAM of netlists decompiled by tools/nexus_vlog.py (ISC). Behaviour as Yosys maps memories onto DP16K, PDP16K and PDPSC16K
// (techlibs/lattice/brams_nexus.txt, brams_map_nexus.v), which is what nextpnr's port renames then land on DP16K pins. Nothing from a vendor file.
// Memory: 2048 9-bit words. Port A writes in PDP modes, port B reads; in DP16K both do both.
// Widths: X1, X2, X4 pick bits of the 8 data bits of a word (no parity) from the low address bits, data on the low pins. X9 is one word, ADx[13:3].
// X18 two words, ADx[13:4], byte enables ADA[1:0] in write. X36 (PDP only) four words, ADx[13:5], byte enables ADA[3:0]; writes take {DIB, DIA}, reads give {DOA, DOB}.
// Reads are synchronous and read the old data on a read of a written address in the same clock (Yosys: "wrtrans all old"); in DP16K a port that writes
// keeps its output ("rdwr no_change"). Outputs start at zero and reset to zero: SYNC only with the clock enable on ("gated_clken"), ASYNC at once. USED output register (OUTREG_x): one more register on the read clock, enabled by the port's CE and cleared by its reset as the first; the outputs then come one clock later. As this project's ECP5 model (lib/ecp5/ebr_sim.v, OUTREG), whose clock enable OCE has no Nexus pin: inferred.
// CS: a word bit 0 needs the pin at 1, a word bit 1 needs the pin at 0 (nextpnr writes CSDECODE inverted). Inferred; see results/nexus-coverage.md.
`timescale 1ns / 1ps
module NX_EBR(
	input [17:0] DIA, DIB,
	input [13:0] ADA, ADB,
	input CLKA, CLKB, CEA, CEB, WEA, WEB, RSTA, RSTB,
	input [2:0] CSA, CSB,
	output [17:0] DOA, DOB
);
	parameter MODE = "PDPSC16K";	// DP16K, PDP16K, PDPSC16K
	parameter WIDTH_A = "X9";
	parameter WIDTH_B = "X9";
	parameter RESET_A = "SYNC";
	parameter RESET_B = "SYNC";
	parameter OUTREG_A = "BYPASSED";
	parameter OUTREG_B = "BYPASSED";
	parameter RELEASE_A = "SYNC";	// ASYNC_RST_RELEASE: how an asynchronous reset ends against the clock; carried for the formal check, not modelled
	parameter RELEASE_B = "SYNC";
	parameter [2:0] CSDECODE_A = 3'b000;
	parameter [2:0] CSDECODE_B = 3'b000;
	parameter INITFILE = "";

	// The routed JSON carries the words inline. File-backed bitstream
	// simulation keeps precedence and uninitialized words remain unknown.
	parameter [18431:0] INIT_DATA = {18432{1'bx}};
	integer init_i;
	reg [17:0] qa, qb;
	reg [8:0] mem [0:2047];
	initial begin
		qa = 0;
		qb = 0;
		if (INITFILE != "")
			$readmemh(INITFILE, mem);
		else
			for (init_i = 0; init_i < 2048; init_i = init_i + 1)
				mem[init_i] = INIT_DATA[9*init_i +: 9];
	end
	wire csa = (CSA ^ CSDECODE_A) == 3'b111;
	wire csb = (CSB ^ CSDECODE_B) == 3'b111;
	localparam PDP = (MODE != "DP16K");
	localparam WA = (WIDTH_A == "X1") ? 1 : (WIDTH_A == "X2") ? 2 : (WIDTH_A == "X4") ? 4 : (WIDTH_A == "X9") ? 9 : (WIDTH_A == "X18") ? 18 : 36;
	localparam WB = (WIDTH_B == "X1") ? 1 : (WIDTH_B == "X2") ? 2 : (WIDTH_B == "X4") ? 4 : (WIDTH_B == "X9") ? 9 : (WIDTH_B == "X18") ? 18 : 36;

	// the value of a read, in the low pins
	function automatic [35:0] rd(input integer w, input [13:0] ad);
		reg [8:0] word;
		begin
			word = mem[ad[13:3]];
			case (w)
				1: rd = word[ad[2:0]];
				2: rd = (word >> (2 * ad[2:1])) & 3;
				4: rd = ad[2] ? word[7:4] : word[3:0];
				9: rd = word;
				18: rd = {mem[{ad[13:4], 1'b1}], mem[{ad[13:4], 1'b0}]};
				default: rd = {mem[{ad[13:5], 2'b11}], mem[{ad[13:5], 2'b10}], mem[{ad[13:5], 2'b01}], mem[{ad[13:5], 2'b00}]};
			endcase
		end
	endfunction

	// nonblocking, so a read on the same edge sees the old data. automatic: two ports call this on one edge,
	// and with static arguments one write was lost in Icarus (shown by a true dual-port design)
	task automatic wr(input integer w, input [13:0] ad, input [35:0] d);
		reg [8:0] word;
		begin
			word = mem[ad[13:3]];
			case (w)
				1: begin word[ad[2:0]] = d[0]; mem[ad[13:3]] <= word; end
				2: begin word[2 * ad[2:1] +: 2] = d[1:0]; mem[ad[13:3]] <= word; end
				4: begin word[4 * ad[2] +: 4] = d[3:0]; mem[ad[13:3]] <= word; end
				9: mem[ad[13:3]] <= d[8:0];
				18: begin
					if (ad[0]) mem[{ad[13:4], 1'b0}] <= d[8:0];
					if (ad[1]) mem[{ad[13:4], 1'b1}] <= d[17:9];
				end
				default: begin
					if (ad[0]) mem[{ad[13:5], 2'b00}] <= d[8:0];
					if (ad[1]) mem[{ad[13:5], 2'b01}] <= d[17:9];
					if (ad[2]) mem[{ad[13:5], 2'b10}] <= d[26:18];
					if (ad[3]) mem[{ad[13:5], 2'b11}] <= d[35:27];
				end
			endcase
		end
	endtask

	reg [35:0] v;
	generate
		if (PDP) begin
			if (RESET_B == "ASYNC") begin
				always @(posedge CLKB, posedge RSTB)
					if (RSTB) begin
						qb <= 0;
						qa <= 0;
					end else if (CEB && csb) begin
						v = rd(WB, ADB);
						qb <= v[17:0];
						if (WB == 36) qa <= v[35:18];
					end
			end else begin
				always @(posedge CLKB)
					if (CEB && csb) begin
						if (RSTB) begin
							qb <= 0;
							qa <= 0;
						end else begin
							v = rd(WB, ADB);
							qb <= v[17:0];
							if (WB == 36) qa <= v[35:18];
						end
					end
			end
			always @(posedge CLKA)
				if (CEA && csa && WEA)
					wr(WA, ADA, {DIB, DIA});
		end else begin
			if (RESET_A == "ASYNC") begin
				always @(posedge CLKA, posedge RSTA)
					if (RSTA) qa <= 0;
					else if (CEA && csa && !WEA) qa <= rd(WA, ADA);
			end else begin
				always @(posedge CLKA)
					if (CEA && csa) begin
						if (RSTA) qa <= 0;
						else if (!WEA) qa <= rd(WA, ADA);
					end
			end
			if (RESET_B == "ASYNC") begin
				always @(posedge CLKB, posedge RSTB)
					if (RSTB) qb <= 0;
					else if (CEB && csb && !WEB) qb <= rd(WB, ADB);
			end else begin
				always @(posedge CLKB)
					if (CEB && csb) begin
						if (RSTB) qb <= 0;
						else if (!WEB) qb <= rd(WB, ADB);
					end
			end
			always @(posedge CLKA)
				if (CEA && csa && WEA)
					wr(WA, ADA, {18'b0, DIA});
			always @(posedge CLKB)
				if (CEB && csb && WEB)
					wr(WB, ADB, {18'b0, DIB});
		end
	endgenerate

	// output registers: PDP modes read both outputs on port B's clock
	wire oclka = PDP ? CLKB : CLKA, ocea = PDP ? CEB : CEA, orsta = PDP ? RSTB : RSTA;
	localparam OASYNC_A = (PDP ? RESET_B : RESET_A) == "ASYNC";
	reg [17:0] ra = 0, rb = 0;
	generate
		if (OASYNC_A) begin
			always @(posedge oclka, posedge orsta)
				if (orsta) ra <= 0;
				else if (ocea) ra <= qa;
		end else begin
			always @(posedge oclka)
				if (ocea) ra <= orsta ? 18'd0 : qa;
		end
		if (RESET_B == "ASYNC") begin
			always @(posedge CLKB, posedge RSTB)
				if (RSTB) rb <= 0;
				else if (CEB) rb <= qb;
		end else begin
			always @(posedge CLKB)
				if (CEB) rb <= RSTB ? 18'd0 : qb;
		end
	endgenerate
	assign DOA = OUTREG_A == "USED" ? ra : qa;
	assign DOB = OUTREG_B == "USED" ? rb : qb;
endmodule

// NX_LRAM: a large RAM block (LRAM_CORE) as tools/nexus_vlog.py reads it: DPSC512K as Yosys infers it (techlibs/lattice/lrams_nexus.txt) and nextpnr packs it.
// 16k x 32, two ports on one clock. Per port: CE gates the port; a write stores the bytes whose BEN_N is low; a read happens only when the port does not
// write, so DO holds during a write ("no_change"); RST clears DO (SYNC: in place of a read, so not while the port writes; ASYNC: at once). A port reading the address the other port
// writes gets the old word ("old"). Chip selects are tied high (the decoder refuses anything else). Behaviour from Yosys' description, not from hardware.
// EBR_SP_EN ENABLE (single port, nextpnr's SP512K): port A as above; port B writes nothing and its outputs are unknown (no model), so a netlist that reads them fails.
module NX_LRAM(input CLK, CEA, CEB, WEA, WEB, RSTA, RSTB, input [13:0] ADA, ADB, input [31:0] DIA, DIB, input [3:0] BENA_N, BENB_N,
	output reg [31:0] DOA = 0, output reg [31:0] DOB = 0);
	parameter RESETMODE = "SYNC";
	parameter ASYNC_RST_RELEASE = "SYNC";	// how an asynchronous reset ends against the clock; carried for the formal check, not modelled
	parameter EBR_SP_EN = "DISABLE";
	localparam SP = EBR_SP_EN == "ENABLE";
	parameter INITFILE = "";
	reg [31:0] mem [0:16383];
	integer i, ja, jb;
	initial begin
		for (i = 0; i < 16384; i = i + 1)
			mem[i] = 0;
		if (INITFILE != "")
			$readmemh(INITFILE, mem);
	end
	always @(posedge CLK) begin
		if (CEA && WEA)
			for (ja = 0; ja < 4; ja = ja + 1)
				if (!BENA_N[ja]) mem[ADA][ja * 8 +: 8] <= DIA[ja * 8 +: 8];
		if (CEB && WEB && !SP)
			for (jb = 0; jb < 4; jb = jb + 1)
				if (!BENB_N[jb]) mem[ADB][jb * 8 +: 8] <= DIB[jb * 8 +: 8];
	end
	generate
		if (RESETMODE == "ASYNC") begin
			always @(posedge CLK, posedge RSTA)
				if (RSTA) DOA <= 0;
				else if (CEA && !WEA) DOA <= mem[ADA];
			always @(posedge CLK, posedge RSTB)
				if (SP) DOB <= 32'bx;
				else if (RSTB) DOB <= 0;
				else if (CEB && !WEB) DOB <= mem[ADB];
		end else begin
			always @(posedge CLK)
				if (CEA && !WEA)
					DOA <= RSTA ? 0 : mem[ADA];
			always @(posedge CLK)
				if (SP)
					DOB <= 32'bx;
				else if (CEB && !WEB)
					DOB <= RSTB ? 0 : mem[ADB];
		end
	endgenerate
endmodule

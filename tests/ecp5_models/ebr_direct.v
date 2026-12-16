// ebr_direct.v (ISC): DP16KD as a direct instance, for what Yosys never infers: the output register (REGMODE), its clock enable OCE and chip-select
// decoding, x9, for the ECP5 model tests (run.sh). Synthesis takes the instance (SYNTHESIS), the check's RTL side the behaviour written out below:
// read latch on the clock, output register behind it clocked with OCE, the reset clears both (SYNC: on the clock and no write in that cycle, ASYNC: at
// once and writes go on). This behaviour rests on the parameter names and on the convention of lib/ecp5/ebr_sim.v, not on a chip: the test
// proves that the settings reach the model through placement, routing and the bitstream. Macros: RGA, RGB REGMODE, WMA, WMB WRITEMODE, RM
// RESETMODE, NOGUARD lets both ports use one word.
`ifndef RGA
`define RGA "NOREG"
`endif
`ifndef RGB
`define RGB "NOREG"
`endif
`ifndef WMA
`define WMA "NORMAL"
`endif
`ifndef WMB
`define WMB "NORMAL"
`endif
`ifndef RM
`define RM "SYNC"
`endif
module top(input clk, input [4:0] aa, ab, input [8:0] da, db, input [7:0] c, output [8:0] qa, qb);
	localparam [319:0] INIT = 320'h0D2C5_1A3F0_07E91_33B28_2C4D6_15AA7_0F0E3_26D19_39C74_0852B_1E6A0_31F4D_04B97_2A1C6_17D38_3E05F;
	reg r0 = 0;
	reg [4:0] la = 0, lb = 0;	// a recently used address, per port
	reg [1:0] n = 0;
	always @(posedge clk) begin
		n <= n + 1;
		if (n == 0) begin la <= aa; lb <= ab; end
		r0 <= &c[4:0];
	end
	wire [4:0] a = c[0] & c[1] ? la : aa, b0 = c[1] ^ c[2] ? lb : ab;
`ifdef NOGUARD
	wire [4:0] b = b0;	// may be the word port A uses: no behaviour for that in lib/ecp5/ebr_sim.v, the check must fail
`else
	wire [4:0] b = b0 == a ? ~b0 : b0;	// never the word port A uses
`endif
`ifdef NOGUARD
	// so that a port can write while the other is enabled: with the writes below, the chip selects (c[3], c[6]) exclude that, and no collision ever happens
	wire cea = c[7] | c[5], ceb = c[0] | c[4], wa = c[4] & c[7], wb = c[0] & c[5], oca = c[4] | c[5], ocb = c[6];
`else
	wire cea = c[7] | c[5], ceb = c[0] | c[4], wa = c[3] & c[4], wb = c[5] & c[6], oca = c[4] | c[5], ocb = c[6];
`endif
`ifdef SYNTHESIS
	DP16KD #(.DATA_WIDTH_A("9"), .DATA_WIDTH_B("9"), .REGMODE_A(`RGA), .REGMODE_B(`RGB), .RESETMODE(`RM), .CSDECODE_A("0b001"), .CSDECODE_B("0b110"),
		.WRITEMODE_A(`WMA), .WRITEMODE_B(`WMB), .GSR("DISABLED"), .INITVAL_00(INIT))
		u (.DIA0(da[0]), .DIA1(da[1]), .DIA2(da[2]), .DIA3(da[3]), .DIA4(da[4]), .DIA5(da[5]), .DIA6(da[6]), .DIA7(da[7]), .DIA8(da[8]),
		.DIB0(db[0]), .DIB1(db[1]), .DIB2(db[2]), .DIB3(db[3]), .DIB4(db[4]), .DIB5(db[5]), .DIB6(db[6]), .DIB7(db[7]), .DIB8(db[8]),
		.ADA3(a[0]), .ADA4(a[1]), .ADA5(a[2]), .ADA6(a[3]), .ADA7(a[4]), .ADA8(1'b0), .ADA9(1'b0), .ADA10(1'b0), .ADA11(1'b0), .ADA12(1'b0), .ADA13(1'b0),
		.ADB3(b[0]), .ADB4(b[1]), .ADB5(b[2]), .ADB6(b[3]), .ADB7(b[4]), .ADB8(1'b0), .ADB9(1'b0), .ADB10(1'b0), .ADB11(1'b0), .ADB12(1'b0), .ADB13(1'b0),
		.CLKA(clk), .CLKB(clk), .CEA(cea), .CEB(ceb), .OCEA(oca), .OCEB(ocb), .WEA(wa), .WEB(wb), .RSTA(r0), .RSTB(r0),
		.CSA0(c[2]), .CSA1(c[6]), .CSA2(1'b0), .CSB0(c[3]), .CSB1(c[1]), .CSB2(1'b1),
		.DOA0(qa[0]), .DOA1(qa[1]), .DOA2(qa[2]), .DOA3(qa[3]), .DOA4(qa[4]), .DOA5(qa[5]), .DOA6(qa[6]), .DOA7(qa[7]), .DOA8(qa[8]),
		.DOB0(qb[0]), .DOB1(qb[1]), .DOB2(qb[2]), .DOB3(qb[3]), .DOB4(qb[4]), .DOB5(qb[5]), .DOB6(qb[6]), .DOB7(qb[7]), .DOB8(qb[8]));
`else
	reg [8:0] mem [0:31];
	integer i;
	initial for (i = 0; i < 32; i = i + 1) mem[i] = INIT[(i / 2) * 20 + (i % 2) * 9 +: 9];
	wire ena = cea && c[2] && !c[6], enb = ceb && !c[3] && c[1];	// CSDECODE
	port #(`RGA, `RM, `WMA) pa (clk, ena, wa, oca, r0, da, mem[a], qa);
	port #(`RGB, `RM, `WMB) pb (clk, enb, wb, ocb, r0, db, mem[b], qb);
	always @(posedge clk) begin
		if (ena && wa && !(`RM == "SYNC" && r0)) mem[a] <= da;
		if (enb && wb && !(`RM == "SYNC" && r0)) mem[b] <= db;
	end
`endif
endmodule

`ifndef SYNTHESIS
module port #(parameter [8*6-1:0] RG = "NOREG", parameter [8*5-1:0] RM = "SYNC", parameter [8*15-1:0] WM = "NORMAL")
	(input clk, en, we, oce, rst, input [8:0] d, m, output [8:0] q);
	reg [8:0] l = 0, r = 0;
	wire blocked = RM == "SYNC" && rst, ar = RM == "ASYNC" && rst;
	assign q = RG == "OUTREG" ? r : l;
	always @(posedge clk or posedge ar)
		if (rst) begin l <= 0; r <= 0; end
		else begin
			if (en) begin
				if (!we || WM == "READBEFOREWRITE") l <= m;
				else if (WM == "WRITETHROUGH") l <= d;
			end
			if (oce) r <= l;
		end
endmodule
`endif

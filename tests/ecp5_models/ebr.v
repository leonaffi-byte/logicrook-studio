// ebr.v (ISC): one block RAM as Yosys infers it, with initial contents, for the ECP5 model tests (run.sh). Macros from
// the case's params.vh: W data bits, AW address bits, U bits of a byte enable (BE: W / U enables), WMODE 0 NORMAL
// (keeps the output while writing), 1 WRITETHROUGH (shows the new data), 2 READBEFOREWRITE (shows the old data), RSTKIND 0
// none, 1 synchronous (blocks the write), 2 asynchronous, PDP one write and one read port, NEG the falling clock edge,
// NOGUARD lets both ports touch one word in a cycle (Yosys's brams.txt gives no behaviour for that). Both ports read while
// writing. Addresses are pseudo-random or a recently used one, so that reads hit written words.
`ifdef NEG
`define EDGE negedge
`else
`define EDGE posedge
`endif
`ifndef WMODE
`define WMODE 0
`endif
`ifndef RSTKIND
`define RSTKIND 0
`endif
`ifndef U
`define U `W
`endif
module top(input clk, input [`AW-1:0] aa, ab, input [`W-1:0] da, db, input [7:0] c, input [3:0] e, output reg [`W-1:0] qa, qb);
	localparam WMODE = `WMODE, RSTKIND = `RSTKIND, U = `U, NB = `W / `U;
	reg [`W-1:0] mem [0:(1 << `AW) - 1];
	integer i;
	initial begin
		qa = 0;
		qb = 0;
		for (i = 0; i < (1 << `AW); i = i + 1) mem[i] = {4{(i * 32'd2654435761) >> 7}};
	end
	reg [`AW-1:0] la = 0, lb = 0;	// a recently used address, per port
	reg [1:0] n = 0;
	reg r0 = 0;
	always @(posedge clk) begin
		n <= n + 1;
		if (n == 0) begin la <= aa; lb <= ab; end
		r0 <= &{c[4:0], e[1:0]};
	end
	wire [`AW-1:0] a = c[0] & c[1] ? la : aa, b0 = c[1] ^ c[2] ? lb : ab;
`ifdef NOGUARD
	wire [`AW-1:0] b = c[5] ? a : b0;
`else
	wire [`AW-1:0] b = b0 == a ? ~b0 : b0;	// never the word port A uses
`endif
	wire ena = c[7] | c[2], enb = c[0] | c[4];
`ifdef BE
	wire [NB-1:0] wa = e[NB-1:0] & {NB{c[3]}}, wb = e[3:4-NB] & {NB{c[6]}};
`else
`ifdef NOGUARD
	wire wa = c[3] & c[4], wb = c[5] & c[6] & (b != a);	// two writes to one word in one cycle: undefined in the RTL too
`else
	wire wa = c[3] & c[4], wb = c[5] & c[6];
`endif
`endif
	wire [NB-1:0] wag = RSTKIND == 1 ? (r0 ? 0 : wa) : wa, wbg = RSTKIND == 1 ? (r0 ? 0 : wb) : wb;	// a synchronous reset blocks the write
	integer k, l;
	always @(`EDGE clk) if (ena) for (k = 0; k < NB; k = k + 1) if (wag[k]) mem[a][k * U +: U] <= da[k * U +: U];
`ifndef PDP
	always @(`EDGE clk) if (enb) for (l = 0; l < NB; l = l + 1) if (wbg[l]) mem[b][l * U +: U] <= db[l * U +: U];
`endif
`define READ(O, AD, WE, D, EN) \
	if (EN) begin \
		if (WMODE == 2 || (WMODE == 0 && !(|WE))) O <= mem[AD]; \
		if (WMODE == 1) for (m = 0; m < NB; m = m + 1) O[m * U +: U] <= WE[m] ? D[m * U +: U] : mem[AD][m * U +: U]; \
	end
	integer m;
	generate
		if (RSTKIND == 2) begin
`ifndef PDP
			always @(`EDGE clk or posedge r0) if (r0) qa <= 0; else `READ(qa, a, wag, da, ena)
`endif
			always @(`EDGE clk or posedge r0) if (r0) qb <= 0; else `READ(qb, b, wbg, db, enb)
		end else if (RSTKIND == 1) begin
`ifndef PDP
			always @(`EDGE clk) if (r0) qa <= 0; else `READ(qa, a, wag, da, ena)
`endif
			always @(`EDGE clk) if (r0) qb <= 0; else `READ(qb, b, wbg, db, enb)
		end else begin
`ifndef PDP
			always @(`EDGE clk) `READ(qa, a, wag, da, ena)
`endif
			always @(`EDGE clk) `READ(qb, b, wbg, db, enb)
		end
	endgenerate
endmodule

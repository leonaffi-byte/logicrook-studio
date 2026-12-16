// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	(* lram *) reg [31:0] m [0:16383]; reg [31:0] qa, qb; reg [13:0] a = 0; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = 0;	// the block starts cleared; said here so that the simulation of the source knows it
	wire [13:0] pa = {a[13:8], din}, pb = {cidx, din, a[2:0]};
	always @(posedge clk) begin
		if (load) m[pa] <= {a, din, a[9:0]};
		if (!load) begin if (rst) qa <= 0; else qa <= m[pa]; end
		qb <= m[pb];
		a <= a + 1; dout <= qa[31:16] ^ qa[15:0] ^ qb[23:8];
	end
endmodule

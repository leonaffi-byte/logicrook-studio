// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] m [0:2047]; reg [8:0] qa, qb; reg [10:0] a = 0; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = 0;
	wire [10:0] pa = {a[10:8], din}, pb = {cidx, din};
	always @(posedge clk) begin
		if (load) m[pa] <= {a[8:0] ^ {din, 1'b1}};
		if (!load) begin if (rst) qa <= 0; else qa <= m[pa]; end
		qb <= m[pb];
		a <= a + 1; dout <= {qa[8:1], qb[8:1]};
	end
endmodule

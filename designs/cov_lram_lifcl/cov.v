// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	(* lram *) reg [31:0] m [0:16383]; reg [31:0] q; reg [13:0] a = 0; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i * 32'h9e3779b1;
	always @(posedge clk) begin if (load) m[{a[13:3], cidx}] <= {din, din ^ 8'h5a, a[7:0], din}; q <= m[{a[13:8], din}]; a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
endmodule

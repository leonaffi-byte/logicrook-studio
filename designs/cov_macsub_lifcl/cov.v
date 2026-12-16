// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [15:0] a, b; reg signed [35:0] c, r;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; b <= {din[3:0], din, cidx, load}; c <= {c[27:0], din}; r <= c - a * b; dout <= r[35:20] ^ r[15:0]; end
endmodule

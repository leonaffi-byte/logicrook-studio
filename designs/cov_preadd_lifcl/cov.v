// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] a, c, b; reg [35:0] p;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; c <= {cidx, load, din, din[3:0]}; b <= {din[3:0], din, cidx, load}; p <= (a + c) * b; dout <= p[33:18] ^ p[15:0]; end
endmodule

// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] x, y; reg [31:0] p; reg [15:0] t;
	always @(posedge clk) begin x <= {din, din ^ 8'h5a}; y <= x; t <= y; p <= x * {cidx, load, din, din[3:0]}; dout <= p[23:8] ^ t; end
endmodule

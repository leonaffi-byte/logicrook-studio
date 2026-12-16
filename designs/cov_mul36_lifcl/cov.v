// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [35:0] x, y; reg [71:0] p;
	always @(posedge clk) begin x <= {din, din ^ 8'h5a, din, cidx, load, din[3:0], din[7]}; y <= {y[27:0], din}; p <= x * y; dout <= p[55:40] ^ p[15:0]; end
endmodule

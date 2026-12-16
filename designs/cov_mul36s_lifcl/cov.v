// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [35:0] x, y; reg signed [71:0] p;
	always @(posedge clk) begin x <= {din, din, din, din, cidx, load}; if (load) y <= {din ^ 8'h96, din, cidx, din, load, din}; if (rst) p <= 0; else p <= x * y; dout <= p[71:56] ^ p[39:24] ^ p[15:0]; end
endmodule

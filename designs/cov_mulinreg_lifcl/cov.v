// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [8:0] x, y; reg signed [17:0] p;
	always @(posedge clk) begin x <= {din[7], din}; y <= {cidx, load, din[3:0], din[7]}; p <= x * y; dout <= p[15:0]; end
endmodule

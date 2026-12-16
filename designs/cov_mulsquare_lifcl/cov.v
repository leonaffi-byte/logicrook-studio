// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] x; reg [17:0] p;
	always @(posedge clk) begin x <= {load, din}; p <= x * x; dout <= p[15:0]; end
endmodule

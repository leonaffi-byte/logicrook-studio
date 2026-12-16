// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] a = 0, b = 0;
	always @(posedge clk) begin if (rst) a <= 0; else a <= a + din; b <= b - {din, cidx}; dout <= (a < b) ? a + b : a - b; end
endmodule

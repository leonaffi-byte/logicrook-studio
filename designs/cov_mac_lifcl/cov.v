// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] a, b; reg [35:0] acc;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c}; b <= {din[3:0], din, cidx, load}; if (rst) acc <= 0; else acc <= acc + a * b; dout <= acc[35:20] ^ acc[15:0]; end
endmodule

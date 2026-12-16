// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire c; (* keep *) DCC gated(.CLKI(clk), .CE(load), .CLKO(c)); reg [15:0] r = 0;
	always @(posedge c) r <= r + 1; always @(posedge clk) dout <= r;
endmodule

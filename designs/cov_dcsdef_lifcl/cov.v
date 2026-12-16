// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire c; (* keep *) DCS sw(.CLK0(clk), .CLK1(clk), .SEL(load), .SELFORCE(1'b0), .DCSOUT(c)); reg [15:0] r = 0;
	always @(posedge c) r <= r + {din, 1'b1}; always @(posedge clk) dout <= r ^ {din, din};
endmodule

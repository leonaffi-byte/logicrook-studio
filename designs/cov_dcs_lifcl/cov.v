// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire c; reg [3:0] dv = 0; (* keep *) DCS #(.DCSMODE("BUF0")) sw(.CLK0(clk), .CLK1(dv[3]), .SEL(load), .SELFORCE(1'b0), .DCSOUT(c)); reg [15:0] r = 0;
	always @(posedge clk) dv <= dv + 1;
	always @(posedge c) r <= r + {din, 1'b1}; always @(posedge clk) dout <= r;
endmodule

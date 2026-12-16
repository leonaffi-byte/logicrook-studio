// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire c, l; (* keep *) PLL #(.ENCLK_CLKOP("ENABLED"), .DIVA("7"), .FBK_MMD_DIG("4"), .REF_MMD_DIG("1"))
		u(.REFCK(clk), .FBKCK(c), .ENCLKOP(1'b1), .PLLRESET(rst), .PLLPOWERDOWN_N(1'b1), .LEGACY(1'b0), .STDBY(1'b0), .CLKOP(c), .LOCK(l));
	reg [14:0] r = 0; always @(posedge c) r <= r + din[0];
	always @(posedge clk) dout <= {r, l};
endmodule

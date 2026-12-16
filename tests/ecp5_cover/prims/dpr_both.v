// TRELLIS_DPR16X4 by direct instance: WCKMUX INV, WREMUX INV
module top(input clk, input we, input [3:0] ra, wa, d, output [3:0] q0);
	TRELLIS_DPR16X4 #(.WCKMUX("INV"), .WREMUX("INV"), .INITVAL(64'h0123456789ABCDEF)) r0 (.DI(d), .WAD(wa), .WRE(we), .WCK(clk), .RAD(ra), .DO(q0));
endmodule

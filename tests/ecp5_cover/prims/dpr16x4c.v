// DPR16X4C (the vendor library's name) by direct instance
module top(input clk, input we, input [3:0] ra, wa, d, output [3:0] q0);
	DPR16X4C #(.INITVAL("0x0123456789ABCDEF")) r0 (.DI(d), .WAD(wa), .WCK(clk), .WRE(we), .RAD(ra), .DO(q0));
endmodule

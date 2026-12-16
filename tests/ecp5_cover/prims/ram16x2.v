// TRELLIS_RAM16X2: the slice's raw RAM cell in Yosys' library; nextpnr has no such cell type in its packer
module top(input clk, input we, input [3:0] ra, wa, input [1:0] d, output [1:0] q0);
	TRELLIS_RAM16X2 #(.INITVAL_0(16'h1234), .INITVAL_1(16'h5678), .WCKMUX("WCK"), .WREMUX("WRE")) r0 (.DI0(d[0]), .DI1(d[1]), .WAD0(wa[0]), .WAD1(wa[1]), .WAD2(wa[2]), .WAD3(wa[3]), .WRE(we), .WCK(clk), .RAD0(ra[0]), .RAD1(ra[1]), .RAD2(ra[2]), .RAD3(ra[3]), .DO0(q0[0]), .DO1(q0[1]));
endmodule

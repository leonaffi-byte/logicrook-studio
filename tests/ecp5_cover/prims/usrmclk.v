// USRMCLK: the SPI flash clock pin from the fabric
module top(input clk, input i, ts, output reg q);
	initial q = 0;
	USRMCLK u (.USRMCLKI(i), .USRMCLKTS(ts));
	always @(posedge clk) q <= i ^ ts;
endmodule

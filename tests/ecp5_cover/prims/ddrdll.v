// DDRDLLA alone, its delay code and lock to the fabric; nextpnr's constraints: placed by the packer next to a DQS group
// device: um-25k CABGA381
module top(input clk, input rst, up, freeze, output lock, output [7:0] code, output reg q);
	initial q = 0;
	wire del;
	DDRDLLA #(.FORCE_MAX_DELAY("NO"), .GSR("DISABLED")) u (.CLK(clk), .RST(rst), .UDDCNTLN(up), .FREEZE(freeze), .DDRDEL(del), .LOCK(lock),
		.DCNTL0(code[0]), .DCNTL1(code[1]), .DCNTL2(code[2]), .DCNTL3(code[3]), .DCNTL4(code[4]), .DCNTL5(code[5]), .DCNTL6(code[6]), .DCNTL7(code[7]));
	always @(posedge clk) q <= lock;
endmodule

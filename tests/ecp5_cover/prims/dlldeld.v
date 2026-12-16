// DLLDELD on a clock input pad, delay code from a DDRDLLA
// pin: clk M1
// device: 25k CABGA256
module top(input clk, input rst, load, move, dir, input d, output reg q, output flag);
	initial q = 0;
	wire del, z;
	DDRDLLA u (.CLK(clk), .RST(rst), .UDDCNTLN(1'b1), .FREEZE(1'b0), .DDRDEL(del));
	DLLDELD v (.A(clk), .DDRDEL(del), .LOADN(load), .MOVE(move), .DIRECTION(dir), .Z(z), .CFLAG(flag));
	always @(posedge z) q <= d;
endmodule

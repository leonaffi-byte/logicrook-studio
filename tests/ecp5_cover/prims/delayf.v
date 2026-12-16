// DELAYF on an input, in front of an IDDRX1F, and on an output behind an ODDRX1F
// pin: d L1
// pin: y K4
module top(input clk, input rst, input load, move, dir, input d, input [1:0] e, output y, output cf, output reg [1:0] q);
	initial q = 0;
	wire w; wire [1:0] i; wire ow;
	DELAYF #(.DEL_MODE("USER_DEFINED"), .DEL_VALUE(5)) u (.A(d), .LOADN(load), .MOVE(move), .DIRECTION(dir), .Z(w), .CFLAG(cf));
	IDDRX1F #(.GSR("DISABLED")) r (.D(w), .SCLK(clk), .RST(rst), .Q0(i[0]), .Q1(i[1]));
	ODDRX1F #(.GSR("DISABLED")) t (.D0(e[0]), .D1(e[1]), .SCLK(clk), .RST(rst), .Q(ow));
	DELAYF #(.DEL_MODE("USER_DEFINED"), .DEL_VALUE(9)) v (.A(ow), .LOADN(load), .MOVE(move), .DIRECTION(dir), .Z(y));
	always @(posedge clk) q <= i;
endmodule

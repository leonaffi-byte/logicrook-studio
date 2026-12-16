// ODDRX1F, left and top side
// pin: y[0] L1
// pin: y[1] A2
module top(input clk, input rst, input [3:0] d, output [1:0] y);
	reg [3:0] r = 0;
	always @(posedge clk) r <= d;
	ODDRX1F #(.GSR("DISABLED")) u0 (.D0(r[0]), .D1(r[1]), .SCLK(clk), .RST(rst), .Q(y[0]));
	ODDRX1F #(.GSR("DISABLED")) u1 (.D0(r[2]), .D1(r[3]), .SCLK(clk), .RST(rst), .Q(y[1]));
endmodule

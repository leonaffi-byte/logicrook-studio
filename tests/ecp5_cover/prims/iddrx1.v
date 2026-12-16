// IDDRX1F, left and top side
// pin: d[0] L1
// pin: d[1] A2
module top(input clk, input rst, input [1:0] d, output reg [3:0] q);
	initial q = 0;
	wire [3:0] w;
	IDDRX1F #(.GSR("DISABLED")) u0 (.D(d[0]), .SCLK(clk), .RST(rst), .Q0(w[0]), .Q1(w[1]));
	IDDRX1F #(.GSR("DISABLED")) u1 (.D(d[1]), .SCLK(clk), .RST(rst), .Q0(w[2]), .Q1(w[3]));
	always @(posedge clk) q <= w;
endmodule

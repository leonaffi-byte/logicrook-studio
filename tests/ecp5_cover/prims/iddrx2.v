// IDDRX2F: fast clock through ECLKSYNCB, slow clock from CLKDIVF
// pin: d L1
// pin: clk M1
module top(input clk, input rst, stop, align, input d, output reg [3:0] q);
	initial q = 0;
	wire eclk, sclk; wire [3:0] w;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("2.0")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(align), .CDIVX(sclk));
	IDDRX2F #(.GSR("DISABLED")) u0 (.D(d), .ECLK(eclk), .SCLK(sclk), .RST(rst), .ALIGNWD(align), .Q0(w[0]), .Q1(w[1]), .Q2(w[2]), .Q3(w[3]));
	always @(posedge sclk) q <= w;
endmodule

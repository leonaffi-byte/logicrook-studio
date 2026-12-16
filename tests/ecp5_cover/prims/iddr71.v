// IDDR71B with CLKDIVF 3.5
// pin: d L1
// pin: clk M1
module top(input clk, input rst, stop, align, input d, output reg [6:0] q);
	initial q = 0;
	wire eclk, sclk; wire [6:0] w;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("3.5")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(align), .CDIVX(sclk));
	IDDR71B #(.GSR("DISABLED")) u0 (.D(d), .ECLK(eclk), .SCLK(sclk), .RST(rst), .ALIGNWD(align), .Q0(w[0]), .Q1(w[1]), .Q2(w[2]), .Q3(w[3]), .Q4(w[4]), .Q5(w[5]), .Q6(w[6]));
	always @(posedge sclk) q <= w;
endmodule

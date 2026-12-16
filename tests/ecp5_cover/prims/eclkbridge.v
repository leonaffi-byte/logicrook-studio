// ECLKBRIDGECS: edge clock across the bridge, in front of ECLKSYNCB, to IDDRX2F
// pin: d L1
// pin: clk M1
// pin: x J1
module top(input clk, input x, sel, input rst, stop, input d, output reg [3:0] q);
	initial q = 0;
	wire b, eclk, sclk; wire [3:0] w;
	ECLKBRIDGECS u (.CLK0(clk), .CLK1(x), .SEL(sel), .ECSOUT(b));
	ECLKSYNCB s (.ECLKI(b), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("2.0")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(1'b0), .CDIVX(sclk));
	IDDRX2F #(.GSR("DISABLED")) i (.D(d), .ECLK(eclk), .SCLK(sclk), .RST(rst), .ALIGNWD(1'b0), .Q0(w[0]), .Q1(w[1]), .Q2(w[2]), .Q3(w[3]));
	always @(posedge sclk) q <= w;
endmodule

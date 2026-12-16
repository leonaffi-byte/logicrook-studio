// ODDR71B with CLKDIVF 3.5
// pin: y L1
// pin: clk M1
module top(input clk, input rst, stop, input [6:0] d, output y, output reg [6:0] q);
	initial q = 0;
	wire eclk, sclk; reg [6:0] r = 0;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("3.5")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(1'b0), .CDIVX(sclk));
	always @(posedge sclk) begin r <= d; q <= r; end
	ODDR71B #(.GSR("DISABLED")) u0 (.D0(r[0]), .D1(r[1]), .D2(r[2]), .D3(r[3]), .D4(r[4]), .D5(r[5]), .D6(r[6]), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(y));
endmodule

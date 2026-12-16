// ODDRX2F: fast clock through ECLKSYNCB, slow clock from CLKDIVF
// pin: y L1
// pin: clk M1
module top(input clk, input rst, stop, input [3:0] d, output y, output reg [3:0] q);
	initial q = 0;
	wire eclk, sclk; reg [3:0] r = 0;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("2.0")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(1'b0), .CDIVX(sclk));
	always @(posedge sclk) begin r <= d; q <= r; end
	ODDRX2F #(.GSR("DISABLED")) u0 (.D0(r[0]), .D1(r[1]), .D2(r[2]), .D3(r[3]), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(y));
endmodule

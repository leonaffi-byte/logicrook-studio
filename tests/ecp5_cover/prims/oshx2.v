// OSHX2A: address and command output
// pin: y L1
// pin: clk M1
module top(input clk, input rst, stop, input [1:0] d, output y, output reg [1:0] q);
	initial q = 0;
	wire eclk, sclk; reg [1:0] r = 0;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("2.0")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(1'b0), .CDIVX(sclk));
	always @(posedge sclk) begin r <= d; q <= r; end
	OSHX2A #(.GSR("DISABLED")) u0 (.D0(r[0]), .D1(r[1]), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(y));
endmodule

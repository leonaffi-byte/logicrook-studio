// benchmark design (ISC): acc8.v with 12 channels, near full on an HX1K
module acc12 (input clk, input rst, input [7:0] din, input [2:0] sel, input [7:0] thr, output [11:0] hit, output [7:0] dout);
	acc8 #(.NCH(12)) a (.clk(clk), .rst(rst), .din(din), .sel(sel), .thr(thr), .hit(hit), .dout(dout));
endmodule

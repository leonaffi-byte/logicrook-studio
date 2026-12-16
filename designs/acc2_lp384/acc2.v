// benchmark design (ISC): acc8 with 2 channels, small enough for the iCE40LP384
module acc2 (input clk, input rst, input [7:0] din, input [2:0] sel, input [7:0] thr, output [1:0] hit, output [7:0] dout);
	acc8 #(.NCH(2)) a (.clk(clk), .rst(rst), .din(din), .sel(sel), .thr(thr), .hit(hit), .dout(dout));
endmodule

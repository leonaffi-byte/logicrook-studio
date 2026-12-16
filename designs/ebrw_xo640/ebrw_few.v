// ebrw with x9 and x18 only, for the 2 EBRs of the smaller parts (ISC)
module ebrw_few(input clk, input rst, input [8:0] din, input [3:0] sel, output [8:0] dout);
	ebrw #(.FEW(1)) u (.clk(clk), .rst(rst), .din(din), .sel(sel), .dout(dout));
endmodule

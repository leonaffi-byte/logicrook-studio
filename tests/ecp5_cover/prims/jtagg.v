// JTAGG: JTAG to the fabric
module top(input clk, input tdo1, tdo2, output reg [8:0] q);
	initial q = 0;
	wire [8:0] w;
	JTAGG #(.ER1("ENABLED"), .ER2("ENABLED")) u (.JTDO1(tdo1), .JTDO2(tdo2), .JTDI(w[0]), .JTCK(w[1]), .JRTI1(w[2]), .JRTI2(w[3]), .JSHIFT(w[4]), .JUPDATE(w[5]), .JRSTN(w[6]), .JCE1(w[7]), .JCE2(w[8]));
	always @(posedge clk) q <= w;
endmodule

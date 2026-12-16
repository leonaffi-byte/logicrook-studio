// OBCO: complementary output pair, an OLVDS by the Yosys macro: true pad in the LPF
// pin: y J1 LVDS
module top(input clk, input d, output y, yn, output reg q);
	initial q = 0;
	OBCO u0 (.I(d), .OT(y), .OC(yn));
	always @(posedge clk) q <= d;
endmodule

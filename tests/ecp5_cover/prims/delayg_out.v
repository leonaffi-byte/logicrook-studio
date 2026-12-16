// DELAYG on an output
// pin: y L1
module top(input clk, input d, output y);
	reg r = 0;
	always @(posedge clk) r <= d;
	DELAYG #(.DEL_MODE("SCLK_ALIGNED")) u (.A(r), .Z(y));
endmodule

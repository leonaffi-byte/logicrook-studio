// DELAYG on an input
// pin: d L1
module top(input clk, input d, output reg q, output y);
	initial q = 0;
	wire w;
	DELAYG #(.DEL_MODE("USER_DEFINED"), .DEL_VALUE(13)) u (.A(d), .Z(w));
	assign y = w;
	always @(posedge clk) q <= w;
endmodule

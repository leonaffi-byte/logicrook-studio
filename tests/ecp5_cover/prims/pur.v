// PUR: power-up reset cell, Yosys black box
module top(input clk, input d, output reg q);
	initial q = 0;
	PUR #(.RST_PULSE(1)) u (.PUR(1'b1));
	always @(posedge clk) q <= d;
endmodule

// tiny.v   two flip-flops, one LUT, a third flip-flop: the path to check by hand (expected in tests/ecp5_time/run.sh)
module tiny(input clk, input a, input b, output reg q);
	reg ra, rb;
	always @(posedge clk) begin
		ra <= a;
		rb <= b;
		q <= ra ^ rb;
	end
endmodule

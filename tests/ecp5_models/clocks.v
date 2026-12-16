// clocks.v (ISC): clocks other than the main one for the ECP5 model tests (run.sh): a flip-flop divider and an input used as a clock, both
// through clock buffers. Data is taken at the falling main clock edge, so that it is stable at any rising edge.
module top(input clk, x, input [3:0] d, output reg [3:0] q1, q2, q3, q4);
	initial begin q1 = 0; q2 = 0; q3 = 0; q4 = 0; end
	reg div = 0;
	reg [3:0] dn = 0;
	always @(posedge clk) div <= ~div;
	always @(negedge clk) dn <= d;
	always @(posedge div) q1 <= dn;
	always @(negedge div) q2 <= dn ^ q1;
	always @(posedge clk) q3 <= q2 ^ dn;
	always @(posedge x) q4 <= q3;	// x moves with the falling main clock edge: not dn, which changes in that same instant
endmodule

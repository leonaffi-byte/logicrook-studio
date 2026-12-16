// SB_PLL40_PAD, half rate output: the reference clock comes from the PLL's own pad
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	wire g;
	reg [7:0] sr = 0;
	wire [2:0] sig;
	reg [2:0] misr = 0;
	always @(posedge g) begin
		sr <= rst ? 8'd0 : {sr[6:0], sin ^ sr[7]};
		misr <= rst ? 3'd0 : {misr[1:0], misr[2]} ^ sig;
	end
	assign q = misr[2];

	wire c, lock;
	SB_PLL40_PAD #(.FEEDBACK_PATH("SIMPLE"), .PLLOUT_SELECT("GENCLK_HALF"), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll (.PACKAGEPIN(clk), .PLLOUTGLOBAL(g), .PLLOUTCORE(c),
		.LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg [1:0] t = 0;
	always @(posedge c) t <= {t[0], sr[0] ^ t[1]};
	assign sig = {lock, t};
endmodule

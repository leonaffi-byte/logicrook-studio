// SB_PLL40_2_PAD, DELAY feedback with a fixed feedback delay: port A the pad's clock, port B the PLL
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	wire g, ga;
	reg [7:0] sr = 0;
	wire [3:0] sig;
	reg [3:0] misr = 0;
	always @(posedge g) begin
		sr <= rst ? 8'd0 : {sr[6:0], sin ^ sr[7]};
		misr <= rst ? 4'd0 : {misr[2:0], misr[3]} ^ sig;
	end
	assign q = misr[3];

	wire ca, cb, lock;
	SB_PLL40_2_PAD #(.FEEDBACK_PATH("DELAY"), .DELAY_ADJUSTMENT_MODE_FEEDBACK("FIXED"), .FDA_FEEDBACK(4'd9), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll (.PACKAGEPIN(clk),
		.PLLOUTGLOBALA(ga), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(g), .PLLOUTCOREB(cb), .LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge ga) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {lock, t2, t1, t0};
endmodule

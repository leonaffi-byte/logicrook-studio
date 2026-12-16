// SB_PLL40_2F_PAD, EXTERNAL feedback from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	wire g;
	reg [7:0] sr = 0;
	wire [3:0] sig;
	reg [3:0] misr = 0;
	always @(posedge g) begin
		sr <= rst ? 8'd0 : {sr[6:0], sin ^ sr[7]};
		misr <= rst ? 4'd0 : {misr[2:0], misr[3]} ^ sig;
	end
	assign q = misr[3];

	wire ca, cb, gb, lock;
	reg fb = 0;
	always @(posedge g) fb <= ~fb;
	SB_PLL40_2F_PAD #(.FEEDBACK_PATH("EXTERNAL"), .PLLOUT_SELECT_PORTA("GENCLK"), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll (.PACKAGEPIN(clk), .EXTFEEDBACK(fb),
		.PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb), .LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {lock, t2, t1, t0};
endmodule

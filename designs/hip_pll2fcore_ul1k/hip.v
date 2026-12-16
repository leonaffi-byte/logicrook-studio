// SB_PLL40_2F_CORE, PHASE_AND_DELAY feedback, port B the 90 degree shift register output
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	wire g;
	reg [7:0] sr = 0;
	wire [4:0] sig;
	reg [4:0] misr = 0;
	always @(posedge g) begin
		sr <= rst ? 8'd0 : {sr[6:0], sin ^ sr[7]};
		misr <= rst ? 5'd0 : {misr[3:0], misr[4]} ^ sig;
	end
	assign q = misr[4];

	wire ca, cb, gb, lock;
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("PHASE_AND_DELAY"), .SHIFTREG_DIV_MODE(1'b0), .PLLOUT_SELECT_PORTA("SHIFTREG_0deg"), .PLLOUT_SELECT_PORTB("SHIFTREG_90deg"),
		.DELAY_ADJUSTMENT_MODE_RELATIVE("FIXED"), .FDA_RELATIVE(4'd5), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll (.REFERENCECLK(clk), .PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb),
		.LOCK(lock), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0, t3 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	always @(negedge ca) t3 <= sr[3] ^ t2;
	assign sig = {lock, t3, t2, t1, t0};
endmodule

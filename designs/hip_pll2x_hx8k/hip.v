// two PLLs on one die: SB_PLL40_CORE and SB_PLL40_2F_CORE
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

	wire g1, c1, lock0, ca, lock1;
	SB_PLL40_CORE #(.FEEDBACK_PATH("SIMPLE"), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll0 (.REFERENCECLK(clk), .PLLOUTGLOBAL(g), .PLLOUTCORE(c1), .LOCK(lock0), .RESETB(~rst), .BYPASS(1'b0));
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("SIMPLE"), .PLLOUT_SELECT_PORTA("GENCLK"), .PLLOUT_SELECT_PORTB("GENCLK_HALF"), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll1 (.REFERENCECLK(clk),
		.PLLOUTGLOBALA(g1), .PLLOUTCOREA(ca), .LOCK(lock1), .RESETB(~rst), .BYPASS(1'b0));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge c1) t0 <= sr[0] ^ t1;
	always @(posedge g1) t1 <= sr[1] ^ t2;
	always @(posedge ca) t2 <= sr[2] ^ t0;
	assign sig = {lock1, lock0, t2, t1, t0};
endmodule

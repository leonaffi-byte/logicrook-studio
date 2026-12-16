// SB_PLL40_2F_CORE: dynamic delays, BYPASS, LATCHINPUTVALUE and ICEGATE, test ports SDI, SCLK, SDO: every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	wire g;
	reg [15:0] sr = 0;
	wire [5:0] sig;
	reg [5:0] misr = 0;
	always @(posedge g) begin
		sr <= rst ? 16'd0 : {sr[14:0], sin ^ sr[15]};
		misr <= rst ? 6'd0 : {misr[4:0], misr[5]} ^ sig;
	end
	assign q = misr[5];

	wire ca, cb, gb, lock, sdo;
	SB_PLL40_2F_CORE #(.FEEDBACK_PATH("DELAY"), .DELAY_ADJUSTMENT_MODE_FEEDBACK("DYNAMIC"), .DELAY_ADJUSTMENT_MODE_RELATIVE("DYNAMIC"), .PLLOUT_SELECT_PORTA("GENCLK"),
		.PLLOUT_SELECT_PORTB("GENCLK_HALF"), .ENABLE_ICEGATE_PORTA(1'b1), .ENABLE_ICEGATE_PORTB(1'b1), .TEST_MODE(1'b1), .DIVR(4'd3), .DIVF(7'd63), .DIVQ(3'd4), .FILTER_RANGE(3'd1)) pll (.REFERENCECLK(clk),
		.PLLOUTGLOBALA(g), .PLLOUTCOREA(ca), .PLLOUTGLOBALB(gb), .PLLOUTCOREB(cb), .DYNAMICDELAY(sr[7:0]), .BYPASS(sr[8]), .LATCHINPUTVALUE(sr[9]),
		.SDI(sr[10]), .SCLK(sr[11]), .SDO(sdo), .LOCK(lock), .RESETB(~rst));
	reg t0 = 0, t1 = 0, t2 = 0;
	always @(posedge ca) t0 <= sr[0] ^ t1;
	always @(posedge gb) t1 <= sr[1] ^ t2;
	always @(posedge cb) t2 <= sr[2] ^ t0;
	assign sig = {sdo, lock, t2, t1, t0, sr[15]};
endmodule

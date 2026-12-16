// SB_SMCCLK: a counter in its domain, sampled into the signature
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [2:0] sr = 0;
	wire [1:0] sig;
	reg [1:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 3'd0 : {sr[1:0], sin ^ sr[2]};
		misr <= rst ? 2'd0 : {misr[0:0], misr[1]} ^ sig;
	end
	assign q = misr[1];

	wire c;
	SB_SMCCLK s (.CLK(c));
	reg [1:0] n = 0;
	always @(posedge c) n <= n + 1;
	reg t = 0;
	always @(posedge clk) t <= n[1];
	assign sig = {t ^ sr[2], sr[0]};
endmodule

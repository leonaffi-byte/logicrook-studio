// SB_WARMBOOT: BOOT, S1, S0 from the fabric (simulated as a log of the three inputs)
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [3:0] sr = 0;
	wire [1:0] sig;
	reg [1:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 4'd0 : {sr[2:0], sin ^ sr[3]};
		misr <= rst ? 2'd0 : {misr[0:0], misr[1]} ^ sig;
	end
	assign q = misr[1];

	SB_WARMBOOT wb (.BOOT(&sr[3:1]), .S1(sr[1]), .S0(sr[2]));
	assign sig = sr[1:0];
endmodule

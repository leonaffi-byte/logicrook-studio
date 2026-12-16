// both SB_FILTER_50NS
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

	SB_FILTER_50NS f0 (.FILTERIN(sr[0]), .FILTEROUT(sig[0]));
	SB_FILTER_50NS f1 (.FILTERIN(sr[2]), .FILTEROUT(sig[1]));
endmodule

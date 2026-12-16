// SB_IO_OD on an LED pad
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, output led);
	reg [1:0] sr = 0;
	wire [0:0] sig;
	reg [0:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 2'd0 : {sr[0:0], sin ^ sr[1]};
		misr <= rst ? 1'd0 : misr ^ sig;
	end
	assign q = misr[0];

	SB_IO_OD #(.PIN_TYPE(6'b011001)) od (.PACKAGEPIN(led), .DOUT0(sr[0]));
	assign sig = sr[1];
endmodule

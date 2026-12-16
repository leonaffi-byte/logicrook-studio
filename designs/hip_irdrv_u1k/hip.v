// SB_LED_DRV_CUR and SB_IR_DRV
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, output irled);
	reg [2:0] sr = 0;
	wire [0:0] sig;
	reg [0:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 3'd0 : {sr[1:0], sin ^ sr[2]};
		misr <= rst ? 1'd0 : misr ^ sig;
	end
	assign q = misr[0];

	wire pu;
	SB_LED_DRV_CUR cur (.EN(sr[2]), .LEDPU(pu));
	SB_IR_DRV #(.IR_CURRENT("0b0000000011")) drv (.IRPU(pu), .IRLEDEN(sr[1]), .IRPWM(sr[0]), .IRLED(irled));
	assign sig = sr[2];
endmodule

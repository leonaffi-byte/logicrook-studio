// SB_RGBA_DRV, CURRENT_MODE 0b0, a different current on each pad
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, output rgb0, output rgb1, output rgb2);
	reg [4:0] sr = 0;
	wire [0:0] sig;
	reg [0:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 5'd0 : {sr[3:0], sin ^ sr[4]};
		misr <= rst ? 1'd0 : misr ^ sig;
	end
	assign q = misr[0];

	SB_RGBA_DRV #(.CURRENT_MODE("0b0"), .RGB0_CURRENT("0b000001"), .RGB1_CURRENT("0b000011"), .RGB2_CURRENT("0b000111")) drv (.CURREN(sr[4]), .RGBLEDEN(sr[3]),
		.RGB0PWM(sr[0]), .RGB1PWM(sr[1]), .RGB2PWM(sr[2]), .RGB0(rgb0), .RGB1(rgb1), .RGB2(rgb2));
	assign sig = sr[4];
endmodule

// SB_LEDDA_IP, every input from the fabric, its PWM outputs into the RGB driver and the signature
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, output rgb0, output rgb1, output rgb2);
	reg [15:0] sr = 0;
	wire [3:0] sig;
	reg [3:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 16'd0 : {sr[14:0], sin ^ sr[15]};
		misr <= rst ? 4'd0 : {misr[2:0], misr[3]} ^ sig;
	end
	assign q = misr[3];

	wire [2:0] pwm;
	wire on;
	SB_LEDDA_IP led (.LEDDCS(sr[0]), .LEDDCLK(clk), .LEDDDAT7(sr[8]), .LEDDDAT6(sr[7]), .LEDDDAT5(sr[6]), .LEDDDAT4(sr[5]), .LEDDDAT3(sr[4]), .LEDDDAT2(sr[3]), .LEDDDAT1(sr[2]), .LEDDDAT0(sr[1]), .LEDDADDR3(sr[12]), .LEDDADDR2(sr[11]), .LEDDADDR1(sr[10]), .LEDDADDR0(sr[9]), .LEDDDEN(sr[13]), .LEDDEXE(sr[14]),
		.PWMOUT0(pwm[0]), .PWMOUT1(pwm[1]), .PWMOUT2(pwm[2]), .LEDDON(on));
	SB_RGBA_DRV #(.CURRENT_MODE("0b1"), .RGB0_CURRENT("0b000001"), .RGB1_CURRENT("0b000011"), .RGB2_CURRENT("0b000111")) drv (.CURREN(1'b1), .RGBLEDEN(sr[15]),
		.RGB0PWM(pwm[0]), .RGB1PWM(pwm[1]), .RGB2PWM(pwm[2]), .RGB0(rgb0), .RGB1(rgb1), .RGB2(rgb2));
	assign sig = {on, pwm};
endmodule

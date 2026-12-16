// SB_BARCODE_DRV
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, output bc);
	reg [2:0] sr = 0;
	wire [0:0] sig;
	reg [0:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 3'd0 : {sr[1:0], sin ^ sr[2]};
		misr <= rst ? 1'd0 : misr ^ sig;
	end
	assign q = misr[0];

	SB_BARCODE_DRV #(.BARCODE_CURRENT("0b0011"), .CURRENT_MODE("0b1")) drv (.CURREN(sr[2]), .BARCODEEN(sr[1]), .BARCODEPWM(sr[0]), .BARCODE(bc));
	assign sig = sr[2];
endmodule

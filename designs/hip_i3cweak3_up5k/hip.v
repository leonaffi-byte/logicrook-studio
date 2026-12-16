// SB_IO_I3C on both I3C pads: tristate output, pull-up enables from the fabric, PULLUP 0, WEAK_PULLUP 1, resistor 3P3K
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, inout i3c0, inout i3c1);
	reg [5:0] sr = 0;
	wire [1:0] sig;
	reg [1:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 6'd0 : {sr[4:0], sin ^ sr[5]};
		misr <= rst ? 2'd0 : {misr[0:0], misr[1]} ^ sig;
	end
	assign q = misr[1];

	wire [1:0] d;
	(* PULLUP_RESISTOR = "3P3K" *) SB_IO_I3C #(.PIN_TYPE(6'b101001), .PULLUP(1'b0), .WEAK_PULLUP(1'b1)) p0 (.PACKAGE_PIN(i3c0), .OUTPUT_ENABLE(sr[1]), .D_OUT_0(sr[0]), .D_IN_0(d[0]), .PU_ENB(sr[4]), .WEAK_PU_ENB(sr[5]));
	(* PULLUP_RESISTOR = "3P3K" *) SB_IO_I3C #(.PIN_TYPE(6'b101001), .PULLUP(1'b0), .WEAK_PULLUP(1'b1)) p1 (.PACKAGE_PIN(i3c1), .OUTPUT_ENABLE(sr[3]), .D_OUT_0(sr[2]), .D_IN_0(d[1]), .PU_ENB(sr[5]), .WEAK_PU_ENB(sr[4]));
	assign sig = d & {sr[3], sr[1]};	// an open pad reads x: only while its output is enabled
endmodule

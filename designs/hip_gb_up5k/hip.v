// global buffers: SB_GB_IO on the clock pad and on a data pad, SB_GB on a divided clock and on a reset from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, input gin);
	wire clk_g;
	reg [5:0] sr = 0;
	wire [5:0] sig;
	reg [5:0] misr = 0;
	always @(posedge clk_g) begin
		sr <= rst ? 6'd0 : {sr[4:0], sin ^ sr[5]};
		misr <= rst ? 6'd0 : {misr[4:0], misr[5]} ^ sig;
	end
	assign q = misr[5];

	wire clk_d, rst_g, gin_g, gin_d;
	SB_GB_IO #(.PIN_TYPE(6'b000001)) io0 (.PACKAGE_PIN(clk), .GLOBAL_BUFFER_OUTPUT(clk_g));
	SB_GB_IO #(.PIN_TYPE(6'b000001)) io1 (.PACKAGE_PIN(gin), .GLOBAL_BUFFER_OUTPUT(gin_g), .D_IN_0(gin_d));
	reg div = 0;
	always @(posedge clk_g) div <= ~div;
	SB_GB gdiv (.USER_SIGNAL_TO_GLOBAL_BUFFER(div), .GLOBAL_BUFFER_OUTPUT(clk_d));
	reg rr = 0;	// the reset changes only when the divided clock falls: no race between the two in a zero-delay simulation
	always @(posedge clk_g) if (div) rr <= sr[5] & sr[4];
	SB_GB grst (.USER_SIGNAL_TO_GLOBAL_BUFFER(rr), .GLOBAL_BUFFER_OUTPUT(rst_g));
	reg [2:0] c = 0;
	always @(posedge clk_d, posedge rst_g) if (rst_g) c <= 0; else c <= c + 1;
	reg [1:0] e = 0;
	always @(posedge clk_g) if (gin_g) e <= e + 1;
	assign sig = {e, c, gin_d};
endmodule

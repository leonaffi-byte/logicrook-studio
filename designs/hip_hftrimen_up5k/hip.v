// SB_HFOSC (divider 0b00, trim inputs from the fabric), enables from the fabric, a counter in each oscillator's domain
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [11:0] sr = 0;
	wire [2:0] sig;
	reg [2:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 12'd0 : {sr[10:0], sin ^ sr[11]};
		misr <= rst ? 3'd0 : {misr[1:0], misr[2]} ^ sig;
	end
	assign q = misr[2];

	reg [8:0] t = 0;
	reg pu = 0, en = 0;
	always @(posedge clk) begin
		t <= rst ? 9'd0 : t + 1;
		pu <= ~rst & (pu | (&t[3:0]));	// with a reset: Synplify ignores initial values, a flip-flop that is only ever set becomes constant 1
		en <= ~rst & pu & ~&t[8:7];
	end
	wire hf;
	SB_HFOSC #(.CLKHF_DIV("0b00"), .TRIM_EN("0b1")) hfosc (.TRIM9(sr[11]), .TRIM8(sr[10]), .TRIM7(sr[9]), .TRIM6(sr[8]), .TRIM5(sr[7]), .TRIM4(sr[6]), .TRIM3(sr[5]), .TRIM2(sr[4]), .TRIM1(sr[3]), .TRIM0(sr[2]), .CLKHFPU(pu), .CLKHFEN(en), .CLKHF(hf));
	reg [3:0] hc = 0;
	always @(posedge hf) hc <= hc + 1;
	assign sig = {hc[3:2], sr[11]};
endmodule

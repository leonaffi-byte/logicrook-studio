// SB_HFOSC (divider 0b01, through the fabric) and SB_LFOSC, enables from the fabric, a counter in each oscillator's domain
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [11:0] sr = 0;
	wire [4:0] sig;
	reg [4:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 12'd0 : {sr[10:0], sin ^ sr[11]};
		misr <= rst ? 5'd0 : {misr[3:0], misr[4]} ^ sig;
	end
	assign q = misr[4];

	reg [8:0] t = 0;
	reg pu = 0, en = 0;
	always @(posedge clk) begin
		t <= rst ? 9'd0 : t + 1;
		pu <= ~rst & (pu | (&t[3:0]));	// with a reset: Synplify ignores initial values, a flip-flop that is only ever set becomes constant 1
		en <= ~rst & pu & ~&t[8:7];
	end
	wire hf;
	(* ROUTE_THROUGH_FABRIC=1 *) SB_HFOSC #(.CLKHF_DIV("0b01")) hfosc (.CLKHFPU(pu), .CLKHFEN(en), .CLKHF(hf));
	reg [3:0] hc = 0;
	always @(posedge hf) hc <= hc + 1;
	wire lf;
	(* ROUTE_THROUGH_FABRIC=1 *) SB_LFOSC lfosc (.CLKLFPU(pu), .CLKLFEN(en), .CLKLF(lf));
	reg [1:0] lc = 0;
	always @(posedge lf) lc <= lc + 1;
	assign sig = {lc, hc[3:2], sr[11]};
endmodule

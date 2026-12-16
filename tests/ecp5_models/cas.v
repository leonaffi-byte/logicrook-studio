// cas.v (ISC): two MULT18X18D in a cascade: the second takes operand A from the first's shift output (SROA -> SRIA, SOURCEA = 1),
// for the ECP5 model tests (run.sh). nextpnr's documentation lists the cascade as not supported; this design shows how far it gets.
// Placed next to each other (cas_place.py sets BEL). The RTL side's behaviour is written out below.
module top(input clk, input [17:0] a, b, c, input [3:0] e, output [35:0] p0, p1, output reg [3:0] t);
	initial t = 0;
	always @(posedge clk) t <= t + e;	// a flip-flop to flip-flop path: nextpnr has no Fmax for a design without one
`ifdef SYNTHESIS
	wire [17:0] s;
	mult18_bus #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0"))
		m0 (.a(a), .b(b), .c(18'd0), .clk({4{clk}}), .ce(4'hf), .rst(4'h0), .sa(1'b0), .sb(1'b0), .sra(1'b0), .srb(1'b0), .sria(), .srib(), .p(p0), .sroa(s));
	mult18_bus #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0"))
		m1 (.a(18'd0), .b(c), .c(18'd0), .clk({4{clk}}), .ce(4'hf), .rst(4'h0), .sa(1'b0), .sb(1'b0), .sra(1'b1), .srb(1'b0), .sria(s), .srib(), .p(p1));
`else
	reg [17:0] ra0 = 0, rb0 = 0, ra1 = 0, rb1 = 0;
	always @(posedge clk) begin
		ra0 <= a;
		rb0 <= b;
		ra1 <= ra0;	// operand A of the second: the first's input register, one stage on
		rb1 <= c;
	end
	assign p0 = ra0 * rb0, p1 = ra1 * rb1;
`endif
endmodule

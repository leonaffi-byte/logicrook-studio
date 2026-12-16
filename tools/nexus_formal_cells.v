// The fabric cells of netlists decompiled by tools/nexus_vlog.py, for the formal check (ISC, scripts/equiv_nexus.sh). Same behaviour as tools/nexus_slice_sim.v, in the form Yosys's
// proc and sat take: the LUT contents are a constant, the start value of a flip-flop an initial value. Block RAM, multipliers and LUT RAM never get here: they are cut out.
module NX_COMB(input A, B, C, D, FCI, SEL, F1, output F, FCO, OFX);
	parameter MODE = "LOGIC";
	parameter K = 0;
	parameter [15:0] INIT = 16'h0000;
	parameter INJECT = "YES";
	localparam inject_p = (INJECT == "YES") ? 1'b1 : 1'b0;
	wire Z = INIT[{D, C, B, A}];
	wire Z3 = INIT[{1'b0, C, B, A}];
	generate
		if (MODE == "CCU2") begin
			assign F = Z ^ (FCI & ~inject_p);
			assign FCO = Z ? FCI : (Z3 & ~inject_p);
		end else begin
			assign F = Z;
			assign FCO = 1'b0;
		end
	endgenerate
	assign OFX = SEL ? F1 : F;
endmodule

module NX_FF(input CLK, CE, LSR, D, output reg Q);
	parameter REGSET = "RESET";
	parameter SRMODE = "LSR_OVER_CE";
	localparam srval = (REGSET == "SET") ? 1'b1 : 1'b0;
	initial Q = srval;
	generate
		if (SRMODE == "ASYNC") begin
			always @(posedge CLK, posedge LSR)
				if (LSR)
					Q <= srval;
				else if (CE)
					Q <= D;
		end else begin
			always @(posedge CLK)
				if (LSR)
					Q <= srval;
				else if (CE)
					Q <= D;
		end
	endgenerate
endmodule

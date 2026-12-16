// Simulation models of the fabric cells in netlists decompiled by tools/nexus_vlog.py (ISC).
// Sources: Yosys techlibs/lattice/cells_sim_nexus.v (OXIDE_COMB, OXIDE_FF, CCU2), nextpnr nexus/pack.cc (LUT RAM pin order), the Oxide
// docs (RAMW pins, in the decompiler). Nothing here comes from a vendor file. Inferred, not measured on silicon: see results/nexus-coverage.md.
`timescale 1ns / 1ps

// One LUT4 of a slice, with its half of the carry and, for K=0, the slice's wide mux.
// LUT address is {D, C, B, A}. CCU2 as Yosys' OXIDE_COMB: INJECT "YES" cuts carry into the sum.
// DPRAM: the same 16 bits are the LUT contents; a write goes to the LUT address that a read of the same RAM address reaches through the
// pin order of nextpnr's pack_lutram: K0 reads RAD0..3 on D, B, C, A; K1 reads them on C, B, D, A.
module NX_COMB(
	input A, B, C, D, FCI, SEL, F1,
	input WAD0, WAD1, WAD2, WAD3, WDI, WCK, WRE,
	output F, FCO, OFX
);
	parameter MODE = "LOGIC";	// LOGIC, CCU2, DPRAM
	parameter K = 0;
	parameter [15:0] INIT = 16'h0000;
	parameter INJECT = "YES";
	localparam inject_p = (INJECT == "YES") ? 1'b1 : 1'b0;

	reg [15:0] lut = INIT;
	wire [3:0] ra = {D, C, B, A};
	wire Z = lut[ra];
	wire Z3 = lut[{1'b0, C, B, A}];
	generate
		if (MODE == "DPRAM") begin
			wire [3:0] wa = (K == 0) ? {WAD0, WAD2, WAD1, WAD3} : {WAD2, WAD0, WAD1, WAD3};
			always @(posedge WCK)
				if (WRE === 1'b1)
					lut[wa] <= WDI;
		end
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

// One flip-flop; the mux settings are applied in the decompiled netlist. Starts at its set or reset value (as Yosys' FD1P3* and OXIDE_FF).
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

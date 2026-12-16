// A clock buffer or edge clock synchroniser with no setting in the bitstream (no enable, no stop) is routing: a wire on the netlist side too. One with a setting is cut out (scripts/equiv_ecp5.py).
module DCCA(input CLKI, CE, output CLKO);
	assign CLKO = CLKI;
endmodule
module ECLKSYNCB(input ECLKI, STOP, output ECLKO);
	assign ECLKO = ECLKI;
endmodule

// DELAYG, DELAYF: no delay in the proof; the delay value is compared in scripts/equiv_ecp5.py
module DELAYG(input A, output Z);
	parameter DEL_MODE = "USER_DEFINED", DEL_VALUE = 0;
	assign Z = A;
endmodule
module DELAYF(input A, output Z);
	parameter DEL_MODE = "USER_DEFINED", DEL_VALUE = 0, WAIT_FOR_EDGE = "DISABLED";
	assign Z = A;
endmodule

// TRELLIS_FF for the formal check (ISC, scripts/equiv_ecp5.sh), read over Yosys's ECP5 cells_sim.v: same behaviour, with
// an initial value Yosys's proc can take as a constant. PRLD reloads from M; the initial value follows REGSET.
module TRELLIS_FF(input CLK, LSR, CE, DI, M, output reg Q);
	parameter GSR = "ENABLED";
	parameter [127:0] CEMUX = "1";
	parameter CLKMUX = "CLK";
	parameter LSRMUX = "LSR";
	parameter SRMODE = "LSR_OVER_CE";
	parameter REGSET = "RESET";
	parameter [127:0] LSRMODE = "LSR";

	wire muxce = CEMUX == "1" ? 1'b1 : CEMUX == "0" ? 1'b0 : CEMUX == "INV" ? ~CE : CE;
	wire muxlsr = LSRMUX == "INV" ? ~LSR : LSR;
	wire muxclk = CLKMUX == "INV" ? ~CLK : CLK;
	wire srval = LSRMODE == "PRLD" ? M : REGSET == "SET";
	initial Q = REGSET == "SET";
	generate
		if (SRMODE == "ASYNC") begin
			always @(posedge muxclk, posedge muxlsr)
				if (muxlsr) Q <= srval;
				else if (muxce) Q <= DI;
		end else begin
			always @(posedge muxclk)
				if (muxlsr) Q <= srval;
				else if (muxce) Q <= DI;
		end
	endgenerate
endmodule

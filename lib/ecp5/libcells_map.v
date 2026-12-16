// libcells_map.v: library cells Yosys knows but nextpnr-ecp5 has no cell type for, as cells it has. scripts/synth.sh applies it
// before synthesis, only when a source names one of them. Behaviour as Yosys' models in techlibs/ecp5/cells_sim.v.

// LUT2: Z = INIT[{B,A}]; as a LUT4 with C = D = 0, whose INIT[{D,C,B,A}] then reads the low four bits
module LUT2 (input A, B, output Z);
	parameter [3:0] INIT = 4'h0;
	LUT4 #(.INIT({4{INIT}})) _TECHMAP_REPLACE_ (.A(A), .B(B), .C(1'b0), .D(1'b0), .Z(Z));
endmodule

// DPR16X4C: the vendor library's name of the 16 x 4 slice RAM, INITVAL a hex string "0x..." (rightmost digit = word 0)
module DPR16X4C (input [3:0] DI, input WCK, WRE, input [3:0] RAD, input [3:0] WAD, output [3:0] DO);
	parameter INITVAL = "0x0000000000000000";
	function [63:0] hex64;
		input [143:0] s;
		reg done;
		reg [7:0] c;
		integer i;
		begin
			done = 1'b0; hex64 = 64'h0;
			for (i = 0; i < 16; i = i + 1)
				if (!done) begin
					c = s[8*i +: 8];
					if (c == "x" || c == "X") done = 1'b1;
					else if (c >= "0" && c <= "9") hex64[4*i +: 4] = c - "0";
					else if (c >= "A" && c <= "F") hex64[4*i +: 4] = 10 + c - "A";
					else if (c >= "a" && c <= "f") hex64[4*i +: 4] = 10 + c - "a";
				end
		end
	endfunction
	localparam [63:0] IV = hex64(INITVAL);
	TRELLIS_DPR16X4 #(.INITVAL(IV), .WCKMUX("WCK"), .WREMUX("WRE")) _TECHMAP_REPLACE_ (.DI(DI), .WAD(WAD), .WRE(WRE), .WCK(WCK), .RAD(RAD), .DO(DO));
endmodule

// TRELLIS_RAM16X2: 16 x 2, bit planes INITVAL_0/INITVAL_1; as a 16 x 4 slice RAM with the upper two bits unused
module TRELLIS_RAM16X2 (input DI0, DI1, input WAD0, WAD1, WAD2, WAD3, input WRE, WCK, input RAD0, RAD1, RAD2, RAD3, output DO0, DO1);
	parameter WCKMUX = "WCK";
	parameter WREMUX = "WRE";
	parameter [15:0] INITVAL_0 = 16'h0000;
	parameter [15:0] INITVAL_1 = 16'h0000;
	function [63:0] planes;
		input [15:0] p0, p1;
		integer i;
		begin
			planes = 64'h0;
			for (i = 0; i < 16; i = i + 1) planes[4*i +: 4] = {2'b00, p1[i], p0[i]};
		end
	endfunction
	localparam [63:0] IV = planes(INITVAL_0, INITVAL_1);
	wire [1:0] nc;
	TRELLIS_DPR16X4 #(.INITVAL(IV), .WCKMUX(WCKMUX), .WREMUX(WREMUX)) _TECHMAP_REPLACE_ (.DI({2'b00, DI1, DI0}),
		.WAD({WAD3, WAD2, WAD1, WAD0}), .WRE(WRE), .WCK(WCK), .RAD({RAD3, RAD2, RAD1, RAD0}), .DO({nc, DO1, DO0}));
endmodule

// INV: Z = ~A, as a LUT4 reading A only
module INV (input A, output Z);
	LUT4 #(.INIT(16'h5555)) _TECHMAP_REPLACE_ (.A(A), .B(1'b0), .C(1'b0), .D(1'b0), .Z(Z));
endmodule

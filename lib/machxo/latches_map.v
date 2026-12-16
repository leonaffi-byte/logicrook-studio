// latches_map.v (ISC): techmap -map of $dlatch for MachXO2 / XO3 / XO3D: a real slice latch instead of Yosys' LUT with feedback. To be
// used after proc, before synth_lattice. Cell XO2_LATCH (a blackbox for Yosys): nextpnr-machxo2 packs it as a TRELLIS_FF with
// REGMODE LATCH (patches/nextpnr-machxo2). lib/machxo/prims_bb.v has its port list.
module \$dlatch (EN, D, Q);
	parameter WIDTH = 0;
	parameter EN_POLARITY = 1'b1;
	input EN;
	input [WIDTH-1:0] D;
	output [WIDTH-1:0] Q;
	genvar i;
	generate
		for (i = 0; i < WIDTH; i = i + 1)
			XO2_LATCH #(.ENMUX(EN_POLARITY ? "EN" : "INV")) l (.E(EN), .D(D[i]), .Q(Q[i]));
	endgenerate
endmodule

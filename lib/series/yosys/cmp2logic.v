// Yosys techmap: $lt/$le/$gt/$ge to plain logic instead of an SB_CARRY chain.
// By default only comparisons with a constant operand (counter >= 25000): ABC
// then builds a LUT tree a few levels deep, as Synplify and LSE do, where the
// carry chain is as long as the operand. -D CMP_ALL maps every comparison.
// Use in the coarse step before alumacc:  techmap -map cmp2logic.v [-D CMP_ALL]
(* techmap_celltype = "$lt $le $gt $ge" *)
module _ul1k_cmp2logic (A, B, Y);
	parameter A_SIGNED = 0;
	parameter B_SIGNED = 0;
	parameter A_WIDTH = 1;
	parameter B_WIDTH = 1;
	parameter Y_WIDTH = 1;
	parameter _TECHMAP_CELLTYPE_ = "";
	parameter [A_WIDTH-1:0] _TECHMAP_CONSTMSK_A_ = 0;
	parameter [B_WIDTH-1:0] _TECHMAP_CONSTMSK_B_ = 0;

	input [A_WIDTH-1:0] A;
	input [B_WIDTH-1:0] B;
	output [Y_WIDTH-1:0] Y;

`ifdef CMP_ALL
	wire _TECHMAP_FAIL_ = 0;
`else
	wire _TECHMAP_FAIL_ = !(&_TECHMAP_CONSTMSK_A_ || &_TECHMAP_CONSTMSK_B_);
`endif

	// operands extended to one common width; signed only if both are (Verilog rule)
	localparam S = A_SIGNED && B_SIGNED;
	localparam W = (A_WIDTH > B_WIDTH ? A_WIDTH : B_WIDTH) + 1;
	wire [W-1:0] a = S ? {{(W-A_WIDTH){A[A_WIDTH-1]}}, A} : {{(W-A_WIDTH){1'b0}}, A};
	wire [W-1:0] b = S ? {{(W-B_WIDTH){B[B_WIDTH-1]}}, B} : {{(W-B_WIDTH){1'b0}}, B};
	// two's complement: flipping the sign bits turns the signed order into the unsigned one
	wire [W-1:0] ua = a ^ {S[0], {(W-1){1'b0}}};
	wire [W-1:0] ub = b ^ {S[0], {(W-1){1'b0}}};

	// ua < ub and ub < ua, from the LSB up
	wire [W:0] ab, ba;
	assign ab[0] = 1'b0;
	assign ba[0] = 1'b0;
	genvar i;
	generate for (i = 0; i < W; i = i + 1) begin : g
		assign ab[i+1] = (~ua[i] & ub[i]) | (~(ua[i] ^ ub[i]) & ab[i]);
		assign ba[i+1] = (~ub[i] & ua[i]) | (~(ua[i] ^ ub[i]) & ba[i]);
	end endgenerate

	wire r = _TECHMAP_CELLTYPE_ == "$lt" ? ab[W] :
	         _TECHMAP_CELLTYPE_ == "$gt" ? ba[W] :
	         _TECHMAP_CELLTYPE_ == "$le" ? ~ba[W] : ~ab[W];
	assign Y = {{(Y_WIDTH-1){1'b0}}, r};
endmodule

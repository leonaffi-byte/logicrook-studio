// Yosys techmap: wide $lt/$le/$gt/$ge as a comparator tree (depth log2 of the width) instead of a carry chain as
// long as the operands. On iCE40 a 63-bit compare is 63 carry cells (~9.4 ns); the tree is a few LUT levels.
// Only comparisons with an operand of at least CMP_MINW bits (default 24) are mapped; the rest stay for alumacc.
// Use in the coarse step before alumacc:  techmap -D CMP_MINW=<n> -map cmptree.v
`ifndef CMP_MINW
`define CMP_MINW 24
`endif
(* techmap_celltype = "$lt $le $gt $ge" *)
module _ice40opt_cmptree (A, B, Y);
	parameter A_SIGNED = 0;
	parameter B_SIGNED = 0;
	parameter A_WIDTH = 1;
	parameter B_WIDTH = 1;
	parameter Y_WIDTH = 1;
	parameter _TECHMAP_CELLTYPE_ = "";

	input [A_WIDTH-1:0] A;
	input [B_WIDTH-1:0] B;
	output [Y_WIDTH-1:0] Y;

	// operands extended to one common width; signed only if both are (Verilog rule)
	localparam S = A_SIGNED && B_SIGNED;
	localparam W = A_WIDTH > B_WIDTH ? A_WIDTH : B_WIDTH;
	wire _TECHMAP_FAIL_ = (A_WIDTH < `CMP_MINW && B_WIDTH < `CMP_MINW) || W > 512;

	wire [W-1:0] a = S ? {{(W-A_WIDTH){A[A_WIDTH-1]}}, A} : {{(W-A_WIDTH){1'b0}}, A};
	wire [W-1:0] b = S ? {{(W-B_WIDTH){B[B_WIDTH-1]}}, B} : {{(W-B_WIDTH){1'b0}}, B};
	// two's complement: flipping the sign bit maps signed order bijectively to unsigned order in W bits
	wire [W-1:0] ua = W == 1 ? (a ^ S[0]) : (a ^ {S[0], {(W-1){1'b0}}});
	wire [W-1:0] ub = W == 1 ? (b ^ S[0]) : (b ^ {S[0], {(W-1){1'b0}}});

	// radix-2 leaf binary tree in heap order: each leaf compares 2 bits of ua and 2 bits of ub (4 inputs = one 4-LUT)
	// only compute the direction needed ($lt/$ge need lt; $gt/$le need gt)
	localparam WANT_LT = (_TECHMAP_CELLTYPE_ == "$lt" || _TECHMAP_CELLTYPE_ == "$ge");
	localparam P = (W + 1) / 2;
	localparam N = P <= 1 ? 1 : P <= 2 ? 2 : P <= 4 ? 4 : P <= 8 ? 8 : P <= 16 ? 16 : P <= 32 ? 32 :
	               P <= 64 ? 64 : P <= 128 ? 128 : 256;
	wire [2*N-1:0] lt, gt, eq;	// ua < ub, ua > ub, ua == ub over the node's bits
	genvar i, k;
	generate
		for (i = 0; i < N; i = i + 1) begin : leaf
			if (2*i + 1 < W) begin
				wire ha = ua[2*i+1], hb = ub[2*i+1], la = ua[2*i], lb = ub[2*i];
				if (WANT_LT) begin
					assign lt[N+i] = (~ha & hb) | (~(ha ^ hb) & ~la & lb);
					assign gt[N+i] = 1'b0;
				end else begin
					assign lt[N+i] = 1'b0;
					assign gt[N+i] = (ha & ~hb) | (~(ha ^ hb) & la & ~lb);
				end
				assign eq[N+i] = ~(ha ^ hb) & ~(la ^ lb);
			end else if (2*i < W) begin
				wire la = ua[2*i], lb = ub[2*i];
				if (WANT_LT) begin
					assign lt[N+i] = ~la & lb;
					assign gt[N+i] = 1'b0;
				end else begin
					assign lt[N+i] = 1'b0;
					assign gt[N+i] = la & ~lb;
				end
				assign eq[N+i] = ~(la ^ lb);
			end else begin
				assign lt[N+i] = 1'b0;
				assign gt[N+i] = 1'b0;
				assign eq[N+i] = 1'b1;
			end
		end
		for (k = 1; k < N; k = k + 1) begin : node
			if (WANT_LT) begin
				assign lt[k] = lt[2*k+1] | (eq[2*k+1] & lt[2*k]);
				assign gt[k] = 1'b0;
			end else begin
				assign lt[k] = 1'b0;
				assign gt[k] = gt[2*k+1] | (eq[2*k+1] & gt[2*k]);
			end
			assign eq[k] = eq[2*k+1] & eq[2*k];
		end
	endgenerate
	assign lt[0] = 1'b0;
	assign gt[0] = 1'b0;
	assign eq[0] = 1'b1;

	wire r = _TECHMAP_CELLTYPE_ == "$lt" ? lt[1] :
	         _TECHMAP_CELLTYPE_ == "$gt" ? gt[1] :
	         _TECHMAP_CELLTYPE_ == "$le" ? ~gt[1] : ~lt[1];
	assign Y = {{(Y_WIDTH-1){1'b0}}, r};
endmodule

// lutchain.v   K LUTs in series between registers, kept by instantiating them: K * 236 ps of logic on the path
module lutchain #(parameter K = 4) (input clk, input d, output reg q);
	reg [K:0] r;
	wire [K:0] w;
	assign w[0] = r[0];
	genvar i;
	generate for (i = 0; i < K; i = i + 1) begin : l
		(* keep *) LUT4 #(.INIT(16'h6666)) u (.A(w[i]), .B(r[i + 1]), .C(1'b0), .D(1'b0), .Z(w[i + 1]));
	end endgenerate
	always @(posedge clk) begin
		r <= {r[K-1:0], d};
		q <= w[K];
	end
endmodule

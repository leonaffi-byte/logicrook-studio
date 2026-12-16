// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [17:0] m [0:511]; reg [17:0] q; reg [8:0] a = 0;
	always @(posedge clk) begin
		if (load & din[0]) m[{a[8:3], cidx}][8:0] <= {din[0], din};
		if (load & din[1]) m[{a[8:3], cidx}][17:9] <= {din[1], din};
		q <= m[{a[8], din}]; a <= a + 1; dout <= q[15:0] ^ {q[17:16], 14'b0};
	end
endmodule

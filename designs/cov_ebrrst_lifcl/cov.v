// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] m [0:511]; reg [8:0] q; reg [8:0] a = 0;
	always @(posedge clk) begin
		if (load) m[{a[8:3], cidx}] <= {din[0], din};
		if (rst) q <= 0; else q <= m[{a[8], din}];
		a <= a + 1; dout <= {dout[6:0], q};
	end
endmodule

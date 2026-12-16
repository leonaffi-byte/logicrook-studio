// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg m [0:8191]; reg q; reg [12:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[12:3], cidx}] <= din[0]; q <= m[{a[12:8], din}]; a <= a + 1; dout <= {dout[14:0], q}; end
endmodule

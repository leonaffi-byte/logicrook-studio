// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [3:0] m [0:15]; reg [7:0] a = 0;
	integer i;
	initial for (i = 0; i < 16; i = i + 1) m[i] = (i * 7) ^ 5;
	wire [3:0] q = m[din[3:0]];
	always @(posedge clk) begin
		if (load) m[cidx ^ din[7:4]] <= din[3:0] ^ a[3:0];
		a <= a + 1;
		dout <= {a, q, q ^ din[3:0], m[a[3:0]]};
	end
endmodule

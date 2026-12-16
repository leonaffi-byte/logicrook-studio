// benchmark design (ISC): two 4-tap 16-bit FIR filters (8 multipliers = the 8 DSPs of an UP5K) with run-time coefficients - multipliers (DSP on UP5K) + adders
module fir (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [15:0] x [0:7], c [0:15];
	reg signed [15:0] s;
	reg signed [35:0] acc0, acc1;
	reg signed [31:0] p [0:15];
	integer i;
	always @(posedge clk) begin
		s <= {din, din ^ 8'h5a};
		x[0] <= rst ? 16'sd0 : s;
		for (i = 1; i < 8; i = i + 1)
			x[i] <= rst ? 16'sd0 : x[i - 1];
		if (rst)
			for (i = 0; i < 16; i = i + 1)
				c[i] <= 16'h0101 * (i + 1);
		else if (load) begin
			c[{1'b0, cidx}] <= s;
			c[{1'b1, cidx}] <= s ^ 16'h1234;
		end
		for (i = 0; i < 4; i = i + 1) begin
			p[i] <= rst ? 32'sd0 : x[2 * i] * c[i];
			p[i + 8] <= rst ? 32'sd0 : x[7 - i] * c[i + 8];
		end
		acc0 <= rst ? 36'd0 : acc0 + p[0] + p[1] + p[2] + p[3];
		acc1 <= rst ? 36'd0 : (acc1 >>> 1) + p[8] + p[9] + p[10] + p[11];
		dout <= acc0[31:16] ^ acc1[27:12];
	end
endmodule

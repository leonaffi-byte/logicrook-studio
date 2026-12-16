// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg a = 0, b = 1, c = 0, d = 1, e = 0, f = 1; reg [9:0] g = 0;
	always @(posedge clk, posedge rst) if (rst) a <= 0; else if (load) a <= din[0];
	always @(posedge clk, posedge rst) if (rst) b <= 1; else if (load) b <= din[1];
	always @(posedge clk) if (rst) c <= 0; else if (load) c <= din[2];
	always @(posedge clk) if (rst) d <= 1; else if (load) d <= din[3];
	always @(negedge clk) e <= din[4] ^ a;
	always @(negedge clk) if (load) f <= din[5] ^ b;
	always @(posedge clk) begin g <= {g[8:0], din[6] ^ e ^ f}; dout <= {a, b, c, d, e, f, g}; end
endmodule

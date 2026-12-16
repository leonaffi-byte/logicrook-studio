// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [17:0] x; reg [35:0] y; reg [53:0] p;
	always @(posedge clk) begin if (rst) x <= 0; else x <= {din, din ^ 8'ha5, cidx[1:0]}; if (load) y <= {din, din, din, din ^ 8'h3c, cidx, load}; p <= x * y; dout <= p[53:38] ^ p[35:20] ^ p[15:0]; end
endmodule

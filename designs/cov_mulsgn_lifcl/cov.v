// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [17:0] x, y; reg signed [35:0] p;
	always @(posedge clk) begin if (rst) x <= 0; else x <= {din, din, din[7:6]}; if (load) y <= {din[3:0], din, cidx, 3'b101}; if (rst) p <= 0; else p <= x * y; dout <= p[31:16] ^ p[15:0]; end
endmodule

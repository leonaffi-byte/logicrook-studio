// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] s = 0; wire [15:0] v;
	genvar i; generate for (i = 0; i < 16; i = i + 1) begin assign v[i] = din[i % 8] ? (cidx[0] ? s[(i + 1) % 16] : s[(i + 2) % 16]) : (cidx[1] ? s[(i + 3) % 16] ^ load : s[(i + 4) % 16] & cidx[2]); end endgenerate
	always @(posedge clk) begin s <= v ^ {din, din}; dout <= s; end
endmodule

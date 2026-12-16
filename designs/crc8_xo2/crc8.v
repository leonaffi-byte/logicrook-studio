// benchmark design (ISC): 8 lanes of CRC-32 (8 bits per cycle) and a 64-bit scrambler - XOR/LUT heavy, no carry chains
module crc8 (input clk, input rst, input [7:0] din, input [2:0] sel, output reg [7:0] dout, output reg [7:0] par);
	function [31:0] crc_step(input [31:0] c, input [7:0] d);
		integer k;
		begin
			crc_step = c;
			for (k = 0; k < 8; k = k + 1)
				crc_step = (crc_step >> 1) ^ (32'hedb88320 & {32{crc_step[0] ^ d[k]}});
		end
	endfunction
	reg [31:0] crc [0:7];
	reg [63:0] scr;
	reg [7:0] x [0:7];
	integer i;
	always @(posedge clk) begin
		scr <= rst ? 64'hffff_ffff_ffff_ffff : {scr[55:0], scr[63:56] ^ scr[45:38] ^ scr[7:0] ^ din};
		for (i = 0; i < 8; i = i + 1) begin
			x[i] <= scr[8 * i +: 8] ^ crc[(i + 1) % 8][31:24];
			crc[i] <= rst ? 32'hffff_ffff : crc_step(crc[i], x[i]);
			par[i] <= ^crc[i];
		end
		dout <= crc[sel][7:0] ^ crc[sel + 3'd1][15:8];
	end
endmodule

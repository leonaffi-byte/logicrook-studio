// benchmark design (ISC): 4 channels of UART receiver -> 512-byte block-RAM FIFO -> CRC-16 -> UART transmitter
module uart (input clk, input rst, input [3:0] rx, input [1:0] mode, output [3:0] tx, output [3:0] led);
	wire [3:0] l [0:3];
	genvar g;
	generate for (g = 0; g < 4; g = g + 1) begin : ch
		uart_ch #(.DIV(13 + g)) u (.clk(clk), .rst(rst), .rx(rx[g]), .mode(mode ^ g), .tx(tx[g]), .led(l[g]));
	end endgenerate
	assign led = l[0] ^ l[1] ^ l[2] ^ l[3];
endmodule

module uart_ch #(parameter DIV = 16) (input clk, input rst, input rx, input [1:0] mode, output reg tx, output reg [3:0] led);
	// receiver
	reg [4:0] rdiv; reg [3:0] rbit; reg [7:0] rsh; reg rbusy, rx1, rx2, rvalid; reg [7:0] rdata;
	always @(posedge clk) begin
		rx1 <= rx; rx2 <= rx1; rvalid <= 0;
		if (rst) begin rbusy <= 0; rdiv <= 0; rbit <= 0; end
		else if (!rbusy) begin
			if (!rx2) begin rbusy <= 1; rdiv <= DIV / 2; rbit <= 0; end
		end else if (rdiv == DIV - 1) begin
			rdiv <= 0; rbit <= rbit + 1;
			if (rbit == 9) begin rbusy <= 0; rvalid <= rx2; rdata <= rsh; end
			else rsh <= {rx2, rsh[7:1]};
		end else rdiv <= rdiv + 1;
	end
	// FIFO in block RAM
	reg [7:0] mem [0:511]; reg [8:0] wa, ra; reg [9:0] level; reg [7:0] rd;
	wire rd_en;
	always @(posedge clk) begin
		if (rvalid && level != 512) mem[wa ^ {mode, 7'd0}] <= rdata ^ {mode, mode, mode, mode};
		rd <= mem[ra ^ {mode, 7'd0}];
		if (rst) begin wa <= 0; ra <= 0; level <= 0; end
		else begin
			if (rvalid && level != 512) wa <= wa + 1;
			if (rd_en) ra <= ra + 1;
			level <= level + (rvalid && level != 512) - rd_en;
		end
	end
	// CRC-16 and transmitter
	reg [15:0] crc; reg [4:0] tdiv; reg [3:0] tbit; reg [9:0] tsh; reg tbusy, tload;
	assign rd_en = !tbusy && !tload && level != 0;
	function [15:0] crc_step(input [15:0] c, input [7:0] d);
		integer k;
		begin
			crc_step = c;
			for (k = 0; k < 8; k = k + 1)
				crc_step = {crc_step[14:0], 1'b0} ^ (16'h1021 & {16{crc_step[15] ^ d[7 - k]}});
		end
	endfunction
	always @(posedge clk) begin
		tload <= rd_en;
		if (rst) begin tbusy <= 0; tx <= 1; crc <= 16'hffff; tdiv <= 0; tbit <= 0; end
		else if (tload) begin
			tsh <= {1'b1, rd ^ crc[15:8], 1'b0}; tbusy <= 1; tdiv <= 0; tbit <= 0;
			crc <= crc_step(crc, rd);
		end else if (tbusy) begin
			if (tdiv == DIV - 1) begin
				tdiv <= 0; tx <= tsh[0]; tsh <= {1'b1, tsh[9:1]}; tbit <= tbit + 1;
				if (tbit == 10) tbusy <= 0;
			end else tdiv <= tdiv + 1;
		end
		led <= {level[9:7] != 0, crc[3:1]};
	end
endmodule

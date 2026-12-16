// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	DPSC512K m (.DIA({din, a[7:0], a[13:6], din ^ 8'h5a}), .DIB(32'd0), .ADA({a[13:8], din}), .ADB(14'd0), .CLK(clk), .CEA(1'b1), .CEB(1'b0), .WEA(load), .WEB(1'b0),
		.CSA(1'b1), .CSB(1'b1), .RSTA(rst), .RSTB(1'b0), .BENA_N(4'd0), .BENB_N(4'd0), .CEOUTA(1'b1), .CEOUTB(1'b1), .DOA(q));
endmodule
`ifndef SYNTHESIS
module DPSC512K(input [31:0] DIA, DIB, input [13:0] ADA, ADB, input CLK, CEA, CEB, WEA, WEB, CSA, CSB, RSTA, RSTB, CEOUTA, CEOUTB, input [3:0] BENA_N, BENB_N,
	output reg [31:0] DOA = 0, output [31:0] DOB, output [1:0] ERRDECA, ERRDECB);
	reg [31:0] m [0:16383]; integer i;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = 0;
	always @(posedge CLK) begin if (CEA && WEA) m[ADA] <= DIA; if (CEA && !WEA) DOA <= RSTA ? 0 : m[ADA]; end
endmodule
`endif

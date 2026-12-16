// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	PDPSC512K #(.OUTREG("NO_REG"), .GSR("DISABLED"), .RESETMODE("SYNC"), .ASYNC_RESET_RELEASE("SYNC"), .ECC_BYTE_SEL("BYTE_EN"), .INITVAL_00({128{40'h00_0f1e_2d3c}}))
		m (.DI({a, din, cidx, load, din[5:0]}), .ADW({a[13:8], din}), .ADR({a[13:8], din ^ {cidx, load, 4'h0}}), .CLK(clk), .CEW(load), .CER(~din[0]), .WE(cidx[2] | load),
		.CSW(1'b1), .CSR(1'b1), .RSTR(rst), .BYTEEN_N({cidx[1:0], ~cidx[1:0]}), .DO(q));
endmodule
`ifndef SYNTHESIS
module PDPSC512K(input [31:0] DI, input [13:0] ADW, ADR, input CLK, CEW, CER, WE, CSW, CSR, RSTR, input [3:0] BYTEEN_N, output reg [31:0] DO = 0, output [1:0] ERRDECA, ERRDECB);
	parameter OUTREG = "", GSR = "", RESETMODE = "", ASYNC_RESET_RELEASE = "", ECC_BYTE_SEL = "";
	parameter [5119:0] INITVAL_00 = 0;
	reg [31:0] m [0:16383]; integer i, j;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i < 128 ? INITVAL_00[i * 40 +: 32] : 0;
	// write port: CEW and WE store the enabled bytes; read port: CER reads, the old word on the written address; RSTR clears DO in place of a read (SYNC only here)
	always @(posedge CLK) if (CEW && CSW && WE) for (j = 0; j < 4; j = j + 1) if (!BYTEEN_N[j]) m[ADW][j * 8 +: 8] <= DI[j * 8 +: 8];
	always @(posedge CLK) if (CER && CSR) DO <= RSTR ? 0 : m[ADR];
endmodule
`endif

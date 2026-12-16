// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [13:0] a = 0; wire [31:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= q[31:16] ^ q[15:0]; end
	SP512K #(.OUTREG("NO_REG"), .GSR("DISABLED"), .RESETMODE("ASYNC"), .ASYNC_RESET_RELEASE("SYNC"), .ECC_BYTE_SEL("BYTE_EN"),
		.INITVAL_00({64{80'h00_1234_5678_00_9abc_def0}}), .INITVAL_7F({128{40'h00_c3a5_5a3c}})) m (.DI({din, a[7:0], din ^ 8'h5a, cidx, load, a[3:0]}),
		.AD({a[13], {6{a[12]}}, din[6:0]}), .CLK(clk), .CE(din[7] | load), .WE(load), .CS(1'b1), .RSTOUT(rst), .CEOUT(1'b1), .BYTEEN_N({cidx[0], 2'b00, cidx[1]}), .DO(q));
endmodule
`ifndef SYNTHESIS
module SP512K(input [31:0] DI, input [13:0] AD, input CLK, CE, WE, CS, RSTOUT, CEOUT, input [3:0] BYTEEN_N, output reg [31:0] DO = 0, output [1:0] ERRDECA, ERRDECB);
	parameter OUTREG = "", GSR = "", RESETMODE = "", ASYNC_RESET_RELEASE = "", ECC_BYTE_SEL = "";
	parameter [5119:0] INITVAL_00 = 0, INITVAL_7F = 0;
	reg [31:0] m [0:16383]; integer i, j;
	initial for (i = 0; i < 16384; i = i + 1) m[i] = i < 128 ? INITVAL_00[i * 40 +: 32] : i >= 16256 ? INITVAL_7F[(i - 16256) * 40 +: 32] : 0;
	// a write stores the enabled bytes and keeps DO; a read otherwise; the reset clears DO at once (ASYNC only here)
	always @(posedge CLK) if (CE && CS && WE) for (j = 0; j < 4; j = j + 1) if (!BYTEEN_N[j]) m[AD][j * 8 +: 8] <= DI[j * 8 +: 8];
	always @(posedge CLK, posedge RSTOUT) if (RSTOUT) DO <= 0; else if (CE && CS && !WE) DO <= m[AD];
endmodule
`endif

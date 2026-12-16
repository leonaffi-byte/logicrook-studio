// PDPW16KD by direct instance, x36 write, x36 read. Reference for the RTL side under !SYNTHESIS: DO[17:0] return DI[35:18] and DO[35:18]
// DI[17:0], as the vendor flow connects the primitive (results/ecp5-coverage.md, x36 block RAM)
module top(input clk, input we, input [8:0] wa, ra, input [35:0] d, output [35:0] q);
`ifdef SYNTHESIS
	PDPW16KD #(.DATA_WIDTH_W(36), .DATA_WIDTH_R(36), .REGMODE("NOREG"), .RESETMODE("SYNC"), .GSR("DISABLED"), .CSDECODE_W("0b000"), .CSDECODE_R("0b000")) r (
		.DI35(d[35]), .DI34(d[34]), .DI33(d[33]), .DI32(d[32]), .DI31(d[31]), .DI30(d[30]), .DI29(d[29]), .DI28(d[28]), .DI27(d[27]), .DI26(d[26]), .DI25(d[25]), .DI24(d[24]), .DI23(d[23]), .DI22(d[22]), .DI21(d[21]), .DI20(d[20]), .DI19(d[19]), .DI18(d[18]),
		.DI17(d[17]), .DI16(d[16]), .DI15(d[15]), .DI14(d[14]), .DI13(d[13]), .DI12(d[12]), .DI11(d[11]), .DI10(d[10]), .DI9(d[9]), .DI8(d[8]), .DI7(d[7]), .DI6(d[6]), .DI5(d[5]), .DI4(d[4]), .DI3(d[3]), .DI2(d[2]), .DI1(d[1]), .DI0(d[0]),
		.ADW8(wa[8]), .ADW7(wa[7]), .ADW6(wa[6]), .ADW5(wa[5]), .ADW4(wa[4]), .ADW3(wa[3]), .ADW2(wa[2]), .ADW1(wa[1]), .ADW0(wa[0]), .BE3(1'b1), .BE2(1'b1), .BE1(1'b1), .BE0(1'b1), .CEW(we), .CLKW(clk), .CSW2(1'b0), .CSW1(1'b0), .CSW0(1'b0),
		.ADR13(ra[8]), .ADR12(ra[7]), .ADR11(ra[6]), .ADR10(ra[5]), .ADR9(ra[4]), .ADR8(ra[3]), .ADR7(ra[2]), .ADR6(ra[1]), .ADR5(ra[0]), .ADR4(1'b0), .ADR3(1'b0), .ADR2(1'b0), .ADR1(1'b0), .ADR0(1'b0), .CER(1'b1), .OCER(1'b1), .CLKR(clk), .CSR2(1'b0), .CSR1(1'b0), .CSR0(1'b0), .RST(1'b0),
		.DO35(q[35]), .DO34(q[34]), .DO33(q[33]), .DO32(q[32]), .DO31(q[31]), .DO30(q[30]), .DO29(q[29]), .DO28(q[28]), .DO27(q[27]), .DO26(q[26]), .DO25(q[25]), .DO24(q[24]), .DO23(q[23]), .DO22(q[22]), .DO21(q[21]), .DO20(q[20]), .DO19(q[19]), .DO18(q[18]),
		.DO17(q[17]), .DO16(q[16]), .DO15(q[15]), .DO14(q[14]), .DO13(q[13]), .DO12(q[12]), .DO11(q[11]), .DO10(q[10]), .DO9(q[9]), .DO8(q[8]), .DO7(q[7]), .DO6(q[6]), .DO5(q[5]), .DO4(q[4]), .DO3(q[3]), .DO2(q[2]), .DO1(q[1]), .DO0(q[0]));
`else
	reg [35:0] mem [0:511]; reg [35:0] rq; integer i; initial begin rq = 0; for (i = 0; i < 512; i = i + 1) mem[i] = 0; end
	always @(posedge clk) begin if (we) mem[wa] <= d; rq <= (we && wa == ra) ? 36'bx : mem[ra]; end
	assign q = {rq[17:0], rq[35:18]};
`endif
endmodule

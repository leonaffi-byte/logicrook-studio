// alu.v (ISC): two MULT18X18D and an ALU54B, connected as nextpnr's packer demands (check_alu), for the ECP5 model tests (run.sh). The
// opcode's meaning is not modelled (results/ecp5-verify.md): the functional check must fail loudly on this design. The formal check
// cuts the ALU out as a black box: wiring and settings, not what it computes. No RTL behaviour is claimed: the RTL side is a stand-in with the same ports.
module top(input clk, input [17:0] a, b, c, d, input [10:0] op, output [53:0] r, output reg [3:0] t);
	initial t = 0;
	always @(posedge clk) t <= t + op[3:0];	// a flip-flop to flip-flop path: nextpnr has no Fmax for a design without one
`ifdef SYNTHESIS
	wire [35:0] pa, pb;
	wire [17:0] roa0, rob0, roa1, rob1;
	wire spa, spb;
	mult18_bus m0 (.a(a), .b(b), .c(18'd0), .clk({4{clk}}), .ce(4'hf), .rst(4'h0), .sa(1'b0), .sb(1'b0), .sra(1'b0), .srb(1'b0), .sria(), .srib(), .p(pa), .roa(roa0), .rob(rob0), .sp(spa));
	mult18_bus m1 (.a(c), .b(d), .c(18'd0), .clk({4{clk}}), .ce(4'hf), .rst(4'h0), .sa(1'b0), .sb(1'b0), .sra(1'b0), .srb(1'b0), .sria(), .srib(), .p(pb), .roa(roa1), .rob(rob1), .sp(spb));
	ALU54B #(.GSR("DISABLED")) u (.SIGNEDIA(spa), .SIGNEDIB(spb),
		.A0(roa0[0]), .A1(roa0[1]), .A2(roa0[2]), .A3(roa0[3]), .A4(roa0[4]), .A5(roa0[5]), .A6(roa0[6]), .A7(roa0[7]), .A8(roa0[8]), .A9(roa0[9]), .A10(roa0[10]), .A11(roa0[11]), .A12(roa0[12]), .A13(roa0[13]), .A14(roa0[14]), .A15(roa0[15]), .A16(roa0[16]), .A17(roa0[17]),
		.A18(rob0[0]), .A19(rob0[1]), .A20(rob0[2]), .A21(rob0[3]), .A22(rob0[4]), .A23(rob0[5]), .A24(rob0[6]), .A25(rob0[7]), .A26(rob0[8]), .A27(rob0[9]), .A28(rob0[10]), .A29(rob0[11]), .A30(rob0[12]), .A31(rob0[13]), .A32(rob0[14]), .A33(rob0[15]), .A34(rob0[16]), .A35(rob0[17]),
		.B0(roa1[0]), .B1(roa1[1]), .B2(roa1[2]), .B3(roa1[3]), .B4(roa1[4]), .B5(roa1[5]), .B6(roa1[6]), .B7(roa1[7]), .B8(roa1[8]), .B9(roa1[9]), .B10(roa1[10]), .B11(roa1[11]), .B12(roa1[12]), .B13(roa1[13]), .B14(roa1[14]), .B15(roa1[15]), .B16(roa1[16]), .B17(roa1[17]),
		.B18(rob1[0]), .B19(rob1[1]), .B20(rob1[2]), .B21(rob1[3]), .B22(rob1[4]), .B23(rob1[5]), .B24(rob1[6]), .B25(rob1[7]), .B26(rob1[8]), .B27(rob1[9]), .B28(rob1[10]), .B29(rob1[11]), .B30(rob1[12]), .B31(rob1[13]), .B32(rob1[14]), .B33(rob1[15]), .B34(rob1[16]), .B35(rob1[17]),
		.MA0(pa[0]), .MA1(pa[1]), .MA2(pa[2]), .MA3(pa[3]), .MA4(pa[4]), .MA5(pa[5]), .MA6(pa[6]), .MA7(pa[7]), .MA8(pa[8]), .MA9(pa[9]), .MA10(pa[10]), .MA11(pa[11]), .MA12(pa[12]), .MA13(pa[13]), .MA14(pa[14]), .MA15(pa[15]), .MA16(pa[16]), .MA17(pa[17]),
		.MA18(pa[18]), .MA19(pa[19]), .MA20(pa[20]), .MA21(pa[21]), .MA22(pa[22]), .MA23(pa[23]), .MA24(pa[24]), .MA25(pa[25]), .MA26(pa[26]), .MA27(pa[27]), .MA28(pa[28]), .MA29(pa[29]), .MA30(pa[30]), .MA31(pa[31]), .MA32(pa[32]), .MA33(pa[33]), .MA34(pa[34]), .MA35(pa[35]),
		.MB0(pb[0]), .MB1(pb[1]), .MB2(pb[2]), .MB3(pb[3]), .MB4(pb[4]), .MB5(pb[5]), .MB6(pb[6]), .MB7(pb[7]), .MB8(pb[8]), .MB9(pb[9]), .MB10(pb[10]), .MB11(pb[11]), .MB12(pb[12]), .MB13(pb[13]), .MB14(pb[14]), .MB15(pb[15]), .MB16(pb[16]), .MB17(pb[17]),
		.MB18(pb[18]), .MB19(pb[19]), .MB20(pb[20]), .MB21(pb[21]), .MB22(pb[22]), .MB23(pb[23]), .MB24(pb[24]), .MB25(pb[25]), .MB26(pb[26]), .MB27(pb[27]), .MB28(pb[28]), .MB29(pb[29]), .MB30(pb[30]), .MB31(pb[31]), .MB32(pb[32]), .MB33(pb[33]), .MB34(pb[34]), .MB35(pb[35]),
		.OP0(op[0]), .OP1(op[1]), .OP2(op[2]), .OP3(op[3]), .OP4(op[4]), .OP5(op[5]), .OP6(op[6]), .OP7(op[7]), .OP8(op[8]), .OP9(op[9]), .OP10(op[10]),
		.R0(r[0]), .R1(r[1]), .R2(r[2]), .R3(r[3]), .R4(r[4]), .R5(r[5]), .R6(r[6]), .R7(r[7]), .R8(r[8]), .R9(r[9]), .R10(r[10]), .R11(r[11]), .R12(r[12]), .R13(r[13]), .R14(r[14]), .R15(r[15]), .R16(r[16]), .R17(r[17]),
		.R18(r[18]), .R19(r[19]), .R20(r[20]), .R21(r[21]), .R22(r[22]), .R23(r[23]), .R24(r[24]), .R25(r[25]), .R26(r[26]), .R27(r[27]), .R28(r[28]), .R29(r[29]), .R30(r[30]), .R31(r[31]), .R32(r[32]), .R33(r[33]), .R34(r[34]), .R35(r[35]),
		.R36(r[36]), .R37(r[37]), .R38(r[38]), .R39(r[39]), .R40(r[40]), .R41(r[41]), .R42(r[42]), .R43(r[43]), .R44(r[44]), .R45(r[45]), .R46(r[46]), .R47(r[47]), .R48(r[48]), .R49(r[49]), .R50(r[50]), .R51(r[51]), .R52(r[52]), .R53(r[53]));
`else
	assign r = {a, b, c};	// stand-in: the check must stop before comparing
`endif
endmodule

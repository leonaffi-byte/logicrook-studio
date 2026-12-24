// Shared post-route models. In simulation each one-bit pin is evaluated
// with four-state case equality. A pull-down accepts only a definite one.
// A pull-up accepts everything except a definite zero. For Trellis LUT
// inputs only an open pin (Z) takes the family-specific UNROUTED value.
// Formal verification ties open inputs before reading these models, then
// uses ordinary binary wires and the explicit mux trees for SAT.
`ifdef FPGAFLOW_FORMAL
`define FPGA_PD(pin) pin
`define FPGA_PU(pin) pin
`define FPGA_TRELLIS(pin) pin
`else
`define FPGA_PD(pin) (pin === 1'b1)
`define FPGA_PU(pin) (pin !== 1'b0)
`define FPGA_TRELLIS(pin) ((pin === 1'b1) || (UNROUTED && pin === 1'bz))
`endif

module SB_GB(input USER_SIGNAL_TO_GLOBAL_BUFFER, output GLOBAL_BUFFER_OUTPUT);
  assign GLOBAL_BUFFER_OUTPUT = USER_SIGNAL_TO_GLOBAL_BUFFER;
endmodule

module SB_LUT4(output O, input I0, I1, I2, I3);
  parameter [15:0] LUT_INIT = 16'h0000;
  wire i0 = `FPGA_PD(I0);
  wire i1 = `FPGA_PD(I1);
  wire i2 = `FPGA_PD(I2);
  wire i3 = `FPGA_PD(I3);
`ifdef FPGAFLOW_FORMAL
  wire [7:0] s3 = i3 ? LUT_INIT[15:8] : LUT_INIT[7:0];
  wire [3:0] s2 = i2 ? s3[7:4] : s3[3:0];
  wire [1:0] s1 = i1 ? s2[3:2] : s2[1:0];
  assign O = i0 ? s1[1] : s1[0];
`else
  assign O = LUT_INIT[{i3,i2,i1,i0}];
`endif
endmodule
module SB_CARRY(output CO, input I0, I1, input CI);
  assign CO = (I0 && I1) || ((I0 || I1) && CI);
endmodule
module SB_DFF(output reg Q = 0, input C, input D); always @(posedge C) Q <= D; endmodule
module SB_DFFE(output reg Q = 0, input C, input E, input D); always @(posedge C) if (E) Q <= D; endmodule
module SB_DFFSR(output reg Q = 0, input C, input R, input D); always @(posedge C) if (R) Q <= 0; else Q <= D; endmodule
module SB_DFFR(output reg Q = 0, input C, input R, input D); always @(posedge C, posedge R) if (R) Q <= 0; else Q <= D; endmodule
module SB_DFFSS(output reg Q = 0, input C, input S, input D); always @(posedge C) if (S) Q <= 1; else Q <= D; endmodule
module SB_DFFS(output reg Q = 0, input C, input S, input D); always @(posedge C, posedge S) if (S) Q <= 1; else Q <= D; endmodule
module SB_DFFESR(output reg Q = 0, input C, input E, input R, input D); always @(posedge C) if (E) begin if (R) Q <= 0; else Q <= D; end endmodule
module SB_DFFESS(output reg Q = 0, input C, input E, input S, input D); always @(posedge C) if (E) begin if (S) Q <= 1; else Q <= D; end endmodule
module SB_DFFER(output reg Q = 0, input C, input E, input R, input D); always @(posedge C, posedge R) if (R) Q <= 0; else if (E) Q <= D; endmodule
module SB_DFFES(output reg Q = 0, input C, input E, input S, input D); always @(posedge C, posedge S) if (S) Q <= 1; else if (E) Q <= D; endmodule

module ICESTORM_LC (
  input I0, I1, I2, I3, CIN, CLK, CEN, SR,
  output LO,
  output O,
  output COUT
);
  parameter [15:0] LUT_INIT = 0;
  parameter [0:0] NEG_CLK = 0;
  parameter [0:0] CARRY_ENABLE = 0;
  parameter [0:0] DFF_ENABLE = 0;
  parameter [0:0] SET_NORESET = 0;
  parameter [0:0] ASYNC_SR = 0;
  parameter [0:0] CIN_CONST = 0;
  parameter [0:0] CIN_SET = 0;

  wire I0_pd = `FPGA_PD(I0);
  wire I1_pd = `FPGA_PD(I1);
  wire I2_pd = `FPGA_PD(I2);
  wire I3_pd = `FPGA_PD(I3);
  wire SR_pd = `FPGA_PD(SR);
  wire CEN_pu = `FPGA_PU(CEN);

  wire mux_cin = CIN_CONST ? CIN_SET : (`FPGA_PD(CIN));
  assign COUT = CARRY_ENABLE ? ((I1_pd && I2_pd) || ((I1_pd || I2_pd) && mux_cin)) : 1'b0;

`ifdef FPGAFLOW_FORMAL
  wire [7:0] lut_s3 = I3_pd ? LUT_INIT[15:8] : LUT_INIT[7:0];
  wire [3:0] lut_s2 = I2_pd ? lut_s3[7:4] : lut_s3[3:0];
  wire [1:0] lut_s1 = I1_pd ? lut_s2[3:2] : lut_s2[1:0];
  wire lut_o = I0_pd ? lut_s1[1] : lut_s1[0];
`else
  wire lut_o = LUT_INIT[{I3_pd,I2_pd,I1_pd,I0_pd}];
`endif
  assign LO = lut_o;

  wire polarized_clk = CLK ^ NEG_CLK;
  reg o_reg = 1'b0;
  always @(posedge polarized_clk)
    if (CEN_pu)
      o_reg <= SR_pd ? SET_NORESET : lut_o;

  reg o_reg_async = 1'b0;
  always @(posedge polarized_clk, posedge SR_pd)
    if (SR_pd)
      o_reg_async <= SET_NORESET;
    else if (CEN_pu)
      o_reg_async <= lut_o;

  assign O = DFF_ENABLE ? (ASYNC_SR ? o_reg_async : o_reg) : lut_o;
endmodule

module SB_IO (
  inout PACKAGE_PIN,
  input LATCH_INPUT_VALUE,
  input CLOCK_ENABLE,
  input INPUT_CLK,
  input OUTPUT_CLK,
  input OUTPUT_ENABLE,
  input D_OUT_0,
  input D_OUT_1,
  output D_IN_0,
  output D_IN_1
);
  parameter [5:0] PIN_TYPE = 6'b000000;
  parameter [0:0] PULLUP = 1'b0;
  parameter [0:0] NEG_TRIGGER = 1'b0;
  parameter IO_STANDARD = "SB_LVCMOS";

  generate
    if (PIN_TYPE[5:2] == 4'b0000) begin
      assign D_IN_0 = PACKAGE_PIN;
      assign D_IN_1 = PACKAGE_PIN;
    end else if (PIN_TYPE[5:2] == 4'b0110) begin
      assign PACKAGE_PIN = D_OUT_0;
      assign D_IN_0 = D_OUT_0;
      assign D_IN_1 = D_OUT_0;
    end else begin
      assign PACKAGE_PIN = OUTPUT_ENABLE ? D_OUT_0 : 1'bz;
      assign D_IN_0 = PACKAGE_PIN;
      assign D_IN_1 = PACKAGE_PIN;
    end
  endgenerate
endmodule

// ECP5/MachXO LUT4 (numeric INIT); Nexus' LUT4 takes a "0x...." string and keeps the Yosys model
`ifndef FPGAFLOW_NEXUS
module LUT4(input A, B, C, D, output Z);
  parameter [15:0] INIT = 16'h0000;
  wire a0 = `FPGA_PD(A);
  wire b0 = `FPGA_PD(B);
  wire c0 = `FPGA_PD(C);
  wire d0 = `FPGA_PD(D);
`ifdef FPGAFLOW_FORMAL
  wire [7:0] s3 = d0 ? INIT[15:8] : INIT[7:0];
  wire [3:0] s2 = c0 ? s3[7:4] : s3[3:0];
  wire [1:0] s1 = b0 ? s2[3:2] : s2[1:0];
  assign Z = a0 ? s1[1] : s1[0];
`else
  assign Z = INIT[{d0,c0,b0,a0}];
`endif
endmodule
`endif

module TRELLIS_IO(inout B, input I, input T, output O);
  parameter DIR = "INPUT";
  parameter DATAMUX_MDDR = "PADDO";
  parameter DATAMUX_ODDR = "PADDO";
  // A pad with an open T drives.
  wire off = `FPGA_PD(T);
  generate
    if (DIR != "INPUT") begin
      assign B = off ? 1'bz : I;
    end
    if (DIR == "OUTPUT") begin
      assign O = I;
    end else begin
      assign O = B;
    end
  endgenerate
endmodule

// Each 16x4 write port is packed into one RAMW. MachXO keeps address
// and data in bus order. ECP5 permutes both in dram_to_ramw_split.
module TRELLIS_RAMW(
  input A0, B0, C0, D0, A1, B1, C1, D1,
  output WADO0, WADO1, WADO2, WADO3, WDO0, WDO1, WDO2, WDO3
);
`ifdef FPGAFLOW_MACHXO
  assign {WADO3, WADO2, WADO1, WADO0} = {D0, C0, B0, A0};
  assign {WDO3, WDO2, WDO1, WDO0} = {D1, C1, B1, A1};
`else
  assign {WADO3, WADO2, WADO1, WADO0} = {A0, C0, B0, D0};
  assign {WDO3, WDO2, WDO1, WDO0} = {B1, D1, A1, C1};
`endif
endmodule

// LUT inputs nextpnr leaves unrouted read a constant in the fabric: 1 on ECP5 (Yosys maps CCU2C with
// D=1), 0 on MachXO2/3/3D (CCU2D with C=D=0). FPGAFLOW_MACHXO selects the MachXO behaviour.
module TRELLIS_COMB(
  input A, B, C, D, M,
  input FCI, F1, FXA, FXB,
  input WD,
  input WAD0, WAD1, WAD2, WAD3,
  input WRE, WCK,
  output F, FCO, OFX
);
  parameter MODE = "LOGIC";
  parameter [15:0] INITVAL = 16'h0;
  parameter CCU2_INJECT1 = "NO";
  parameter WREMUX = "WRE";
  parameter WCKMUX = "WCK";
  parameter IS_Z1 = 1'b0;
  // set by the engine on a copy of the netlist: FXA/FXB connected (the formal model cannot test that)
  parameter FPGAFLOW_L6 = 1'b0;

`ifdef FPGAFLOW_MACHXO
  localparam [0:0] UNROUTED = 1'b0;
`else
  localparam [0:0] UNROUTED = 1'b1;
`endif
  wire a0 = `FPGA_TRELLIS(A);
  wire b0 = `FPGA_TRELLIS(B);
  wire c0 = `FPGA_TRELLIS(C);
  wire d0 = `FPGA_TRELLIS(D);
  wire fci0 = `FPGA_PD(FCI);
`ifdef FPGAFLOW_FORMAL
  wire [7:0] s3 = d0 ? INITVAL[15:8] : INITVAL[7:0];
  wire [3:0] s2 = c0 ? s3[7:4] : s3[3:0];
  wire [1:0] s1 = b0 ? s2[3:2] : s2[1:0];
  wire l4o = a0 ? s1[1] : s1[0];
`else
  wire l4o = INITVAL[{d0,c0,b0,a0}];
`endif
  // carry generate term: CCU2C (ECP5) uses INIT[3:0], CCU2D (MachXO2/3/3D) ~INIT[15:12]
`ifdef FPGAFLOW_MACHXO
  wire [3:0] lut2_init = ~INITVAL[15:12];
`else
  wire [3:0] lut2_init = INITVAL[3:0];
`endif
`ifdef FPGAFLOW_FORMAL
  wire [1:0] s1_2 = b0 ? lut2_init[3:2] : lut2_init[1:0];
  wire l2o = a0 ? s1_2[1] : s1_2[0];
`else
  wire l2o = lut2_init[{b0,a0}];
`endif

  generate
    if (MODE == "CCU2") begin
      wire gated_cin = (CCU2_INJECT1 == "YES") ? 1'b0 : fci0;
      wire gated_l2  = (CCU2_INJECT1 == "YES") ? 1'b0 : l2o;
      assign F = l4o ^ gated_cin;
      assign FCO = (~l4o & gated_l2) | (l4o & fci0);
    end else if (MODE == "DPRAM") begin: distributed_ram
      // INITVAL and the read address use physical LUT order. ECP5
      // exchanges the high and low address bits. MachXO does not.
`ifdef FPGAFLOW_MACHXO
      wire [3:0] write_addr = {WAD3, WAD2, WAD1, WAD0};
`else
      wire [3:0] write_addr = {WAD0, WAD2, WAD1, WAD3};
`endif
      reg [15:0] ram = INITVAL;
      wire clk = WCKMUX == "INV" ? ~WCK : WCK;
      wire en = WREMUX == "INV" ? ~WRE : WREMUX == "1" ? 1'b1 : WREMUX == "0" ? 1'b0 : WRE;
      always @(posedge clk)
        if (en) ram[write_addr] <= WD;
      assign F = ram[{D, C, B, A}];
      assign FCO = 1'b0;
    end else begin
      assign F = l4o;
      assign FCO = 1'b0;
    end
  endgenerate

`ifdef FPGAFLOW_FORMAL
  wire use_l6 = IS_Z1 || FPGAFLOW_L6;
`else
  wire use_l6 = IS_Z1 || (FXA !== 1'bz && FXA !== 1'bx) || (FXB !== 1'bz && FXB !== 1'bx);
`endif
  assign OFX = use_l6 ? (M ? FXB : FXA) : (M ? F1 : F);
endmodule

module TRELLIS_FF(input CLK, LSR, CE, DI, M, output reg Q);
  parameter GSR = "ENABLED";
  parameter [127:0] CEMUX = "1";
  parameter CLKMUX = "CLK";
  parameter LSRMUX = "LSR";
  parameter SRMODE = "LSR_OVER_CE";
  parameter REGSET = "RESET";
  parameter [127:0] LSRMODE = "LSR";
  parameter SD = "1";

  wire muxce, muxlsr, muxclk, d_in, srval;
  generate
    if (CEMUX == "1" || CEMUX == "1 ") assign muxce = 1'b1;
    else if (CEMUX == "0" || CEMUX == "0 ") assign muxce = 1'b0;
    else if (CEMUX == "INV") assign muxce = ~CE;
    else assign muxce = `FPGA_PU(CE);

    if (LSRMUX == "0" || LSRMUX == "0 ") assign muxlsr = 1'b0;
    else if (LSRMUX == "1" || LSRMUX == "1 ") assign muxlsr = 1'b1;
    else if (LSRMUX == "INV") assign muxlsr = ~LSR;
    else assign muxlsr = `FPGA_PD(LSR);

    if (CLKMUX == "INV") assign muxclk = ~CLK;
    else assign muxclk = CLK;

    if (SD == "0" || SD == "0 ") assign d_in = M;
    else assign d_in = DI;

    if (LSRMODE == "PRLD") assign srval = M;
    else assign srval = (REGSET == "SET") ? 1'b1 : 1'b0;
  endgenerate

  initial Q = (REGSET == "SET") ? 1'b1 : 1'b0;
  generate
    if (SRMODE == "ASYNC") begin
      always @(posedge muxclk, posedge muxlsr)
        if (muxlsr) Q <= srval;
        else if (muxce) Q <= d_in;
    end else begin
      always @(posedge muxclk)
        if (muxlsr) Q <= srval;
        else if (muxce) Q <= d_in;
    end
  endgenerate
endmodule

module OXIDE_COMB(
  input A, B, C, D,
  input SEL, F1, FCI,
  input WAD0, WAD1, WAD2, WAD3, WD, WDI, WCK, WRE,
  output F, FCO, OFX
);
  parameter MODE = "LOGIC";
  parameter [15:0] INIT = 16'h0000;
  // nextpnr sets INJECT on the first half of a CCU2 only; the bitstream default is no injection
  parameter INJECT = "NO";

  wire a0 = `FPGA_PD(A);
  wire b0 = `FPGA_PD(B);
  wire c0 = `FPGA_PD(C);
  wire d0 = `FPGA_PD(D);
  wire fci0 = `FPGA_PD(FCI);
  wire sel0 = `FPGA_PD(SEL);

`ifdef FPGAFLOW_FORMAL
  wire [7:0] s3 = d0 ? INIT[15:8] : INIT[7:0];
  wire [3:0] s2 = c0 ? s3[7:4] : s3[3:0];
  wire [1:0] s1 = b0 ? s2[3:2] : s2[1:0];
  wire Z = a0 ? s1[1] : s1[0];
  wire [3:0] s2_3 = c0 ? INIT[7:4] : INIT[3:0];
  wire [1:0] s1_3 = b0 ? s2_3[3:2] : s2_3[1:0];
  wire Z3 = a0 ? s1_3[1] : s1_3[0];
`else
  wire Z = INIT[{d0,c0,b0,a0}];
  wire Z3 = INIT[{1'b0,c0,b0,a0}];
`endif

  generate
    if (MODE == "CCU2") begin
      localparam inject_p = (INJECT == "YES") ? 1'b1 : 1'b0;
      assign F = Z ^ (fci0 & ~inject_p);
      assign FCO = Z ? fci0 : (Z3 & ~inject_p);
    end else begin
      assign F = Z;
      assign FCO = 1'b0;
    end
  endgenerate
  assign OFX = sel0 ? F1 : F;
endmodule

module OXIDE_FF(input CLK, LSR, CE, DI, M, output reg Q);
  parameter GSR = "ENABLED";
  parameter [127:0] CEMUX = "1";
  parameter CLKMUX = "CLK";
  parameter LSRMUX = "LSR";
  parameter REGDDR = "DISABLED";
  parameter SRMODE = "LSR_OVER_CE";
  parameter REGSET = "RESET";
  parameter [127:0] LSRMODE = "LSR";
  parameter SEL = "M";

  wire muxce, muxlsr, muxclk, d_in, srval;
  generate
    if (CEMUX == "1" || CEMUX == "1 ") assign muxce = 1'b1;
    else if (CEMUX == "0" || CEMUX == "0 ") assign muxce = 1'b0;
    else if (CEMUX == "INV") assign muxce = ~CE;
    else assign muxce = `FPGA_PU(CE);

    if (LSRMUX == "0" || LSRMUX == "0 ") assign muxlsr = 1'b0;
    else if (LSRMUX == "1" || LSRMUX == "1 ") assign muxlsr = 1'b1;
    else if (LSRMUX == "INV") assign muxlsr = ~LSR;
    else assign muxlsr = `FPGA_PD(LSR);

    if (CLKMUX == "INV") assign muxclk = ~CLK;
    else assign muxclk = CLK;

    if (SEL == "M") assign d_in = M;
    else assign d_in = DI;

    if (LSRMODE == "PRLD") assign srval = M;
    else assign srval = (REGSET == "SET") ? 1'b1 : 1'b0;
  endgenerate

  initial Q = (REGSET == "SET") ? 1'b1 : 1'b0;
  generate
    if (SRMODE == "ASYNC") begin
      always @(posedge muxclk, posedge muxlsr)
        if (muxlsr) Q <= srval;
        else if (muxce) Q <= d_in;
    end else begin
      always @(posedge muxclk)
        if (muxlsr) Q <= srval;
        else if (muxce) Q <= d_in;
    end
  endgenerate
endmodule

// constant drivers nextpnr-nexus inserts
module VCC_DRV(output Z); assign Z = 1'b1; endmodule
module GND_DRV(output Z); assign Z = 1'b0; endmodule
module DCCA(input CLKI, input CE, output CLKO);
  assign CLKO = CLKI;
endmodule
module DCC(input CLKI, input CE, output CLKO);
  parameter CEMUX = "1";
  assign CLKO = CLKI;
endmodule
module SEIO33_CORE(input I, input T, input I3CWKPU, input I3CRESEN, output O, inout B);
  parameter TMUX = "T";
  parameter IMUX = "I";
  parameter I3CWKPUMUX = "1";
  parameter I3CRESENMUX = "1";
  generate
    if (TMUX == "1" || TMUX == "1 ") begin
      assign O = B;
    end else if (TMUX == "0" || TMUX == "0 ") begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      assign B = i_eff;
      assign O = i_eff;
    end else begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      wire t_eff = (TMUX == "INV") ? ~T : T;
      assign B = t_eff ? 1'bz : i_eff;
      assign O = B;
    end
  endgenerate
endmodule
module SEIO18_CORE(input I, input T, input I3CWKPU, input I3CRESEN, output O, inout B);
  parameter TMUX = "T";
  parameter IMUX = "I";
  parameter I3CWKPUMUX = "1";
  parameter I3CRESENMUX = "1";
  generate
    if (TMUX == "1" || TMUX == "1 ") begin
      assign O = B;
    end else if (TMUX == "0" || TMUX == "0 ") begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      assign B = i_eff;
      assign O = i_eff;
    end else begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      wire t_eff = (TMUX == "INV") ? ~T : T;
      assign B = t_eff ? 1'bz : i_eff;
      assign O = B;
    end
  endgenerate
endmodule
module DIFFIO18_CORE(input I, input T, output O, inout B);
  parameter TMUX = "T";
  parameter IMUX = "I";
  generate
    if (TMUX == "1" || TMUX == "1 ") begin
      assign O = B;
    end else if (TMUX == "0" || TMUX == "0 ") begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      assign B = i_eff;
      assign O = i_eff;
    end else begin
      wire i_eff = (IMUX == "0" || IMUX == "0 ") ? 1'b0 :
                   (IMUX == "1" || IMUX == "1 ") ? 1'b1 :
                   (IMUX == "INV") ? ~I : I;
      wire t_eff = (TMUX == "INV") ? ~T : T;
      assign B = t_eff ? 1'bz : i_eff;
      assign O = B;
    end
  endgenerate
endmodule

`undef FPGA_PD
`undef FPGA_PU
`undef FPGA_TRELLIS

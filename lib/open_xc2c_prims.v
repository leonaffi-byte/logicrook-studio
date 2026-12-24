// SPDX-License-Identifier: MPL-2.0
// CoolRunner-II primitives that open_xc2c.py accepts in a design, under the names of the Xilinx CPLD libraries.
// Add this file to your own simulation. The fitter reads it by itself. For the divider, only the ratio and the
// high reset come from a source. Its phase after power-up is an assumption here: it starts low.

module FDD #(parameter INIT = 1'b0) (output reg Q, input C, input D);
  initial Q = INIT;
  always @(posedge C or negedge C) Q <= D;
endmodule

module FDDC #(parameter INIT = 1'b0) (output reg Q, input C, input CLR, input D);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge CLR) if (CLR) Q <= 0; else Q <= D;
endmodule

module FDDP #(parameter INIT = 1'b0) (output reg Q, input C, input D, input PRE);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge PRE) if (PRE) Q <= 1; else Q <= D;
endmodule

module FDDCP #(parameter INIT = 1'b0) (output reg Q, input C, input CLR, input D, input PRE);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge CLR or posedge PRE) if (CLR) Q <= 0; else if (PRE) Q <= 1; else Q <= D;
endmodule

module FDDCE #(parameter INIT = 1'b0) (output reg Q, input C, input CE, input CLR, input D);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge CLR) if (CLR) Q <= 0; else if (CE) Q <= D;
endmodule

module FDDPE #(parameter INIT = 1'b0) (output reg Q, input C, input CE, input D, input PRE);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge PRE) if (PRE) Q <= 1; else if (CE) Q <= D;
endmodule

module FDDCPE #(parameter INIT = 1'b0) (output reg Q, input C, input CE, input CLR, input D, input PRE);
  initial Q = INIT;
  always @(posedge C or negedge C or posedge CLR or posedge PRE) if (CLR) Q <= 0; else if (PRE) Q <= 1; else if (CE) Q <= D;
endmodule

module CLK_DIV2 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 0) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV4 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 1) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV6 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 2) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV8 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 3) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV10 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 4) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV12 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 5) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV14 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 6) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV16 (output reg CLKDV, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN) if (n == 7) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV2R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 0) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV4R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 1) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV6R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 2) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV8R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 3) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV10R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 4) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV12R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 5) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV14R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 6) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

module CLK_DIV16R (output reg CLKDV, input CDRST, input CLKIN);
  reg [2:0] n = 0;
  initial CLKDV = 0;
  always @(posedge CLKIN or posedge CDRST) if (CDRST) begin n <= 0; CLKDV <= 0; end else if (n == 7) begin n <= 0; CLKDV <= ~CLKDV; end else n <= n + 1;
endmodule

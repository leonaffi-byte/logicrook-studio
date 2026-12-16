// Synthesize only the DUT. Icarus compares the result to independently
// calculated pin defaults, truth table entries, and carry functions.
`ifdef DUT
module cells(input [4:0] x, input clk, output [8:0] y);
  localparam [15:0] INIT = 16'h9a35;
  SB_LUT4 #(.LUT_INIT(INIT)) sb(.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .O(y[0]));
  LUT4 #(.INIT(INIT)) lut(.A(x[0]), .B(x[1]), .C(x[2]), .D(x[3]), .Z(y[1]));
  ICESTORM_LC #(.LUT_INIT(INIT), .CARRY_ENABLE(1), .DFF_ENABLE(1)) lc(
    .I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .CIN(x[4]),
    .CEN(x[4]), .CLK(clk), .SR(1'b0), .LO(y[2]), .COUT(y[3]), .O(y[8]));
  TRELLIS_COMB #(.INITVAL(INIT), .MODE("CCU2")) trellis(
    .A(x[0]), .B(x[1]), .C(x[2]), .D(x[3]), .FCI(x[4]), .F(y[4]), .FCO(y[5]));
  OXIDE_COMB #(.INIT(INIT), .MODE("CCU2")) oxide(
    .A(x[0]), .B(x[1]), .C(x[2]), .D(x[3]), .FCI(x[4]), .F(y[6]), .FCO(y[7]));
endmodule
`else
module test;
  localparam [15:0] INIT = 16'h9a35;
  reg [4:0] x, pd;
  reg [3:0] tr;
  reg clk = 0;
  reg [8:0] want = 0;
  wire [8:0] got;
  cells dut(.x(x), .clk(clk), .y(got));
  integer i, j;
  initial begin
    for (i = 0; i < 1024; i=i+1) begin
      for (j = 0; j < 5; j=j+1) begin
        case ((i >> (2*j)) & 3)
          0: x[j] = 0;
          1: x[j] = 1;
          2: x[j] = 1'bx;
          3: x[j] = 1'bz;
        endcase
        pd[j] = (x[j] === 1'bz || x[j] === 1'bx) ? 0 : x[j];
      end
      tr = pd[3:0];
`ifndef FPGAFLOW_MACHXO
      for (j = 0; j < 4; j=j+1)
        if (x[j] === 1'bz) tr[j] = 1;
`endif
      want[2:0] = {3{INIT[pd[3:0]]}};
      want[3] = (pd[1] & pd[2]) | (pd[1] & pd[4]) | (pd[2] & pd[4]);
      want[4] = INIT[tr] ^ pd[4];
`ifdef FPGAFLOW_MACHXO
      want[5] = INIT[tr] ? pd[4] : ~INIT[12+tr[1:0]];
`else
      want[5] = INIT[tr] ? pd[4] : INIT[tr[1:0]];
`endif
      want[6] = INIT[pd[3:0]] ^ pd[4];
      want[7] = INIT[pd[3:0]] ? pd[4] : INIT[pd[2:0]];
      if (x[4] === 1'b1 || x[4] === 1'bz || x[4] === 1'bx)
        want[8] = want[0];
      #5 clk = 1;
      #1 if (got !== want) $fatal(1, "input %b expected %b got %b", x, want, got);
      #4 clk = 0;
    end
    $display("1024 combinations passed");
  end
endmodule
`endif

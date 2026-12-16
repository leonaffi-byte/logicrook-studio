// One packed 16 x 4 distributed RAM. The initial word at address i is i.
`ifdef DUT
module cells(input [3:0] wa, ra, d, input clk, we, output [3:0] q);
  wire [3:0] addr, data;
  TRELLIS_RAMW write_ports(
    .A0(wa[0]), .B0(wa[1]), .C0(wa[2]), .D0(wa[3]),
    .A1(d[0]), .B1(d[1]), .C1(d[2]), .D1(d[3]),
    .WADO0(addr[0]), .WADO1(addr[1]), .WADO2(addr[2]), .WADO3(addr[3]),
    .WDO0(data[0]), .WDO1(data[1]), .WDO2(data[2]), .WDO3(data[3]));
  localparam [63:0] INIT = 64'hff00_f0f0_cccc_aaaa;
  genvar b;
  generate for (b = 0; b < 4; b = b+1) begin: bits
    TRELLIS_COMB #(.MODE("DPRAM"), .INITVAL(INIT[16*b +: 16]),
      .WCKMUX(b < 2 ? "WCK" : "INV"), .WREMUX(b % 2 ? "INV" : "WRE")) ram(
      .A(ra[0]), .B(ra[1]), .C(ra[2]), .D(ra[3]),
      .WAD0(addr[0]), .WAD1(addr[1]), .WAD2(addr[2]), .WAD3(addr[3]),
      .WD(data[b]), .WCK(b < 2 ? clk : ~clk), .WRE(b % 2 ? ~we : we), .F(q[b]));
  end endgenerate
endmodule
`else
module test;
  reg [3:0] wa, ra, d;
  reg clk = 0, we = 0;
  wire [3:0] q;
  cells dut(wa, ra, d, clk, we, q);
  reg [3:0] words [0:15];
  integer i, j;
  task check;
    begin
      #1 if (q !== words[ra])
        $fatal(1, "address %d expected %b got %b", ra, words[ra], q);
    end
  endtask
  initial begin
    for (i = 0; i < 16; i = i+1) begin
      words[i] = i;
      ra = i;
      check;
    end
    for (i = 0; i < 16; i = i+1) begin
      wa = i;
      d = ~wa;
      we = 1;
      ra = wa;
      check;
      ra = wa ^ 4'h5;
      #1 clk = 1;
      words[i] = d;
      check;
      ra = wa;
      check;
      d = wa;
      #1 clk = 0;
      check;
      we = 0;
      #1 clk = 1;
      check;
      #1 clk = 0;
      for (j = 0; j < 16; j = j+1) begin
        ra = j;
        check;
      end
    end
    $display("MachXO RAM passed");
  end
endmodule
`endif

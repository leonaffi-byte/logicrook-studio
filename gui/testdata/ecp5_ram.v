`timescale 1ns/1ps
module test;
    reg clk = 0, we = 0;
    wire q;
    // Two ports at address 0. Port A can write, B always reads.
    ECP5_EBR #(
        .DATA_WIDTH_A("9"), .DATA_WIDTH_B("9"), .INIT_DATA(18432'd1),
        .TIE_MASK(~((80'd1 << 66) | (80'd1 << 67) | (80'd1 << 71))),
        .TIE_VAL((80'd1 << 64) | (80'd1 << 69))
    ) block_ram (.CLKA(clk), .CLKB(clk), .WEA(we), .DOB0(q));

    reg [3:0] wa = 1, ra = 1;
    wire [3:0] addr, data;
    wire f;
    TRELLIS_RAMW w(.D0(wa[0]), .B0(wa[1]), .C0(wa[2]), .A0(wa[3]),
        .C1(1'b0), .A1(1'b1), .D1(1'b0), .B1(1'b1),
        .WADO0(addr[0]), .WADO1(addr[1]), .WADO2(addr[2]), .WADO3(addr[3]),
        .WDO0(data[0]), .WDO1(data[1]), .WDO2(data[2]), .WDO3(data[3]));
    TRELLIS_COMB #(.MODE("DPRAM"), .INITVAL(16'h0100)) slice(
        .A(ra[3]), .C(ra[2]), .B(ra[1]), .D(ra[0]), .WCK(clk), .WRE(we),
        .WAD0(addr[0]), .WAD1(addr[1]), .WAD2(addr[2]), .WAD3(addr[3]),
        .WD(data[0]), .F(f));
    initial begin
        #5 clk = 1;
        #5 if (q !== 1 || f !== 1 || addr !== 1 || data !== 4'ha) $fatal(1, "initial contents");
        clk = 0; we = 1;
        #5 clk = 1;
        #5 if (q !== 1'bx || f !== 0) $fatal(1, "same-edge collision or distributed write");
        clk = 0; we = 0;
        #5 clk = 1;
        #5 if (q !== 0) $fatal(1, "subsequent read");
        $display("RAM passed");
    end
endmodule

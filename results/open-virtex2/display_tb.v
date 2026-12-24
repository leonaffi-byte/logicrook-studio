// SPDX-License-Identifier: MPL-2.0

module font_rom(input clka,input [6:0] addra, output reg [7:0] douta);
reg [7:0] mem[0:127];
initial begin $readmemb("font_rom.mif",mem,0,87);douta=0; end
always @(posedge clka) douta<=mem[addra];
endmodule
module tb;
reg clk=0,kb_clock=1,data=0;
wire [28:0] a,b;
mylab4 src(kb_clock,data,clk,a[27],a[28],a[24],a[25],a[26],a[23:16],a[15:8],a[7:0]);
chip img(kb_clock,data,clk,b[28],b[27],b[26],b[25],b[24],b[23],b[22],b[21],b[20],b[19],b[18],b[17],b[16],b[15],b[14],b[13],b[12],b[11],b[10],b[9],b[8],b[7],b[6],b[5],b[4],b[3],b[2],b[1],b[0]);
integer i,bad=0,colors=0;
initial begin
 src.vga_unit.pcount=0;src.vga_unit.hsync_count=0;src.vga_unit.vsync_count=0;src.vga_unit.pixel_clock=0;
 src.vga_unit.red=0;src.vga_unit.green=0;src.vga_unit.blue=0;src.vga_unit.hsync=0;src.vga_unit.vsync=0;
 #10;
 for(i=0;i<160000;i=i+1) begin
  #5; clk=1;#5;clk=0;#5;
  if(a!==b) begin if(bad<6) $display("%d %h %h",i,a,b); bad=bad+1;end
  if(a[23:0]==24'hff0000) colors=colors+1;
 end
 $display("bad %d colors %d",bad,colors);
end
endmodule

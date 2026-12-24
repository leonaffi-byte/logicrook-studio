// SPDX-License-Identifier: MPL-2.0

module tb;
reg clk=1,d=0;
wire [3:0] a,b;
keyb src(clk,d,a);
chip img(clk,d,b[0],b[1],b[2],b[3]);
integer i,j,bad=0,moves=0;
reg [3:0] prev=0;
reg [7:0] scan;
reg [7:0] codes [0:9];
initial begin
 {codes[0],codes[1],codes[2],codes[3],codes[4],codes[5],codes[6],codes[7],codes[8],codes[9]}=80'h161e26252e363d3e4645;
 #10;
 for(i=0;i<2000;i=i+1) begin
  scan=(i%2) ? 8'hf0 : (i%4==0 ? codes[(i/4)%10] : $random);
  for(j=0;j<11;j=j+1) begin
   if(j==0) d=0; else if(j<9) d=scan[j-1]; else if(j==9) d=~^scan; else d=1;
   #10;clk=0;#10;clk=1;#10;
   if(a!==b) begin if(bad<5) $display("%d %d %b %b",i,j,a,b); bad=bad+1;end
   if(a!==prev) moves=moves+1;prev=a;
  end
 end
 if (bad == 0 && moves > 900) $display("PASS 22000 keyboard cycles, %d changes", moves);
 else $display("differences %d changes %d",bad,moves);
end
endmodule

module demo(input clk,d, output reg [7:0] led=0); reg [53:0] c=0; always @(posedge clk) c<={c[52:0],d}; wire [53:0] prod=c[26:0]*c[53:27]; always @(posedge clk) led<=prod[30:23]; endmodule


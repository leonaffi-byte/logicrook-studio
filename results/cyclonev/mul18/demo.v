module demo(input clk,d, output reg [7:0] led=0); reg [35:0] c=0; always @(posedge clk) c<={c[34:0],d}; wire [35:0] prod=c[17:0]*c[35:18]; always @(posedge clk) led<=prod[23:16]; endmodule


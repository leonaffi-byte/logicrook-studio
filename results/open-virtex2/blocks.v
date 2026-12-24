module top(input clk, input we, input [9:0] addr, input [15:0] din, output reg [15:0] dout, output [31:0] prod);
(* ram_style = "block" *) reg [15:0] mem[0:1023];
integer i;
initial for (i = 0; i < 1024; i = i + 1) mem[i] = (i * 97) ^ 16'h1234;
always @(posedge clk) begin if(we) mem[addr] <= din; dout<=mem[addr]; end
assign prod=$signed(din)*$signed(dout);
endmodule

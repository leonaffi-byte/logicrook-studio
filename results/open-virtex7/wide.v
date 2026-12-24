// SPDX-License-Identifier: MPL-2.0
module top(input clk,input [5:0] a, input rst,en, output reg [3:0] q=4'b1010,output z,output t,output [7:0] sum);
always @(posedge clk or posedge rst) if(rst) q[0]<=1;else if(en) q[0]<=a[0];
always @(posedge clk or posedge rst) if(rst) q[1]<=0;else if(en) q[1]<=a[1];
always @(posedge clk) if(rst) q[2]<=1;else if(en) q[2]<=a[2];
always @(posedge clk) if(rst) q[3]<=0;else if(en) q[3]<=a[3];
assign z= (a[0] & a[1]) ^ (a[2] & a[3]) ^ (a[4] & a[5]);
assign t= en ? ^a[4:0] : 1'bz;
assign sum={a,a[3:2]}+{q,q};
endmodule

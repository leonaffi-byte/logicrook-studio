// SPDX-License-Identifier: MPL-2.0
module top(input clk, en, we, input [9:0] addr,
           input signed [7:0] a, b, output reg [15:0] q);
  reg [15:0] mem [0:1023];
  initial begin
    mem[0] = 16'hcafe;
    mem[1] = 16'hbabe;
    mem[1023] = 16'h8123;
  end
  always @(posedge clk) if (en) begin
    if (we) mem[addr] <= a * b;
    q <= mem[addr];
  end
endmodule

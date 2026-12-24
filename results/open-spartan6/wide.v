// SPDX-License-Identifier: MPL-2.0
// Long carry chains, a shared sum and comparison, constants and a one-hot state machine.
module wide(input clk, input rst, input [7:0] a, output [7:0] y, output less, output zero, output one);
  reg [35:0] acc = 0, last = 0;
  reg [4:0] state = 5'b00001;
  wire [36:0] diff = {1'b0, acc} - {1'b0, last};
  always @(posedge clk)
    if (rst) begin acc <= 0; last <= 0; state <= 5'b00001; end
    else begin
      state <= {state[3:0], state[4]};
      if (state[0]) acc <= acc + {a, 20'd0, a};
      if (state[2]) last <= diff[35:0] ^ {28'd0, a};
      if (state[4]) acc <= acc - 36'd12345;
    end
  assign y = diff[35:28] ^ diff[7:0];
  assign less = diff[36];
  assign zero = 1'b0, one = 1'b1;
endmodule

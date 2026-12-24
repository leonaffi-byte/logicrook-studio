// SPDX-License-Identifier: MPL-2.0
// Use with tristate.v. A weak external driver reveals the sampled pad
// value without creating contention against a driven output.
module tb;
  reg clk, a, b, ext;
  wire yn, ye, ys, yw, pn, pe, ps, pw, rn, re_, rs, rw;
  top dut(clk, a, b, yn, ye, ys, yw, pn, pe, ps, pw, rn, re_, rs, rw);
  assign (weak0, weak1) pn = ext, pe = ext, ps = ext, pw = ext;
  integer i;
  initial begin
    for (i = 0; i < 16; i = i + 1) begin
      clk = 0;
      a = i[3];
      #1 clk = 1;
      #1 {a, b, ext} = i[2:0];
      #1 $display("%b", {yn, ye, ys, yw, rn, re_, rs, rw});
    end
  end
endmodule

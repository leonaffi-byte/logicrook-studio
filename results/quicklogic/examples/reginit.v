// EOS S3 PD64. Registers with explicit 0 and 1 initial values (emulated via
// NOT-gate push-back around 0-initialized EOS S3 flip-flops) plus sync reset.
module reginit (input wire clk, input wire rst, input wire en, output reg [3:0] q);
  initial q = 4'b1010;
  always @(posedge clk)
    if (rst) q <= 4'b0101;
    else if (en) q <= q + 4'd1;
endmodule

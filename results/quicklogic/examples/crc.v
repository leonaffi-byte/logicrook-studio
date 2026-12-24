// EOS S3 WR42. Serial CRC-8 (x^8+x^2+x+1) with a parity output.
module crc (input wire clk, input wire rst, input wire d, output reg [7:0] c, output wire odd);
  wire f = c[7] ^ d;
  assign odd = ^c;
  always @(posedge clk or posedge rst)
    if (rst) c <= 8'hff;
    else c <= {c[6:0], 1'b0} ^ (f ? 8'h07 : 8'h00);
endmodule

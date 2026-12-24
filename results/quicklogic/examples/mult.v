// EOS S3 PU64. Hard 16x16 multiplier (PB-MULT) with external clock and IO_n aliases.
module mult (input wire clk, input wire rst, input wire en, output reg [3:0] q);
  reg [15:0] a, b;
  wire [31:0] prod;
  qlal4s3_mult_16x16_cell u_mult (
    .Amult(a),
    .Bmult(b),
    .Valid_mult(1'b1),
    .Cmult(prod)
  );
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      a <= 16'd1;
      b <= 16'd3;
      q <= 4'd0;
    end else if (en) begin
      a <= a + 16'd1;
      b <= b + 16'd2;
      q <= prod[3:0] ^ prod[7:4];
    end
  end
endmodule

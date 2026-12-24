// EOS S3 PD64. Bidirectional (inout) BIDIR and SDIOMUX pads plus SDIOMUX input
// and output, all decoded and verified against RTL.
module sdiobidir (
    input wire clk, input wire rst, input wire oe, input wire s_in,
    output reg s_out, inout wire b_io, inout wire s_io, output reg [1:0] q);
  reg d;
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      d <= 1'b0;
      s_out <= 1'b0;
      q <= 2'b00;
    end else begin
      d <= d ^ s_in ^ b_io;
      s_out <= d ^ s_io;
      q <= {b_io, s_io};
    end
  end
  assign b_io = oe ? d : 1'bz;
  assign s_io = oe ? ~d : 1'bz;
endmodule

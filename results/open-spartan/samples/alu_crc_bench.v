// Compact timing-sensitive 16-bit barrel-rotate, ALU, and CRC-16 benchmark.
// Uses the same 11-pin top-level interface (clk, rst, en, led[7:0]) as top.v
// so it runs directly with every board UCF in results/open-spartan/samples/.
module top(
  input wire clk,
  input wire rst,
  input wire en,
  output reg [7:0] led
);
  reg [15:0] acc_a;
  reg [15:0] acc_b;
  reg [15:0] crc_reg;
  reg [3:0]  op_sel;

  // Combinational 16-bit barrel rotator
  wire [15:0] rot1 = op_sel[0] ? {acc_a[14:0], acc_a[15]}    : acc_a;
  wire [15:0] rot2 = op_sel[1] ? {rot1[13:0],  rot1[15:14]}  : rot1;
  wire [15:0] rot4 = op_sel[2] ? {rot2[11:0],  rot2[15:12]}  : rot2;
  wire [15:0] rot8 = op_sel[3] ? {rot4[7:0],   rot4[15:8]}   : rot4;

  // 16-bit carry-chain ALU operations
  wire [15:0] sum_ab = rot8 + acc_b;
  wire [15:0] dif_ab = acc_b - rot8;
  wire [15:0] mix_ab = (rot8 ^ acc_b ^ crc_reg) + {acc_b[7:0], rot8[15:8]};

  reg [15:0] alu_next;
  always @(*) begin
    case (op_sel[1:0])
      2'd0: alu_next = sum_ab;
      2'd1: alu_next = dif_ab;
      2'd2: alu_next = mix_ab;
      default: alu_next = (sum_ab ^ dif_ab) + 16'h9E37;
    endcase
  end

  // Unrolled 4-bit CRC-16-CCITT step driven by folded ALU nibble
  function [15:0] crc16_nib;
    input [15:0] c;
    input [3:0]  d;
    integer i;
    reg [15:0] tmp;
    reg fb;
    begin
      tmp = c;
      for (i = 3; i >= 0; i = i - 1) begin
        fb = tmp[15] ^ d[i];
        tmp = {tmp[14:0], 1'b0} ^ (fb ? 16'h1021 : 16'h0000);
      end
      crc16_nib = tmp;
    end
  endfunction

  wire [3:0] alu_fold = alu_next[15:12] ^ alu_next[11:8] ^ alu_next[7:4] ^ alu_next[3:0];
  wire [15:0] crc_next = crc16_nib(crc_reg, alu_fold);

  always @(posedge clk) begin
    if (rst) begin
      acc_a   <= 16'h1357;
      acc_b   <= 16'h2468;
      crc_reg <= 16'hFFFF;
      op_sel  <= 4'd0;
      led     <= 8'h00;
    end else if (en) begin
      acc_a   <= alu_next;
      acc_b   <= acc_a ^ crc_next;
      crc_reg <= crc_next;
      op_sel  <= op_sel + 4'd1;
      led     <= crc_next[15:8] ^ crc_next[7:0];
    end
  end
endmodule

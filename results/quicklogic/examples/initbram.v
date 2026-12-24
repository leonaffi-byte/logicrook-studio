// EOS S3 WR42. Initialized 512x8 block RAM (PB-RAM). Contents are exported to
// initbram_ram.mem for Cortex-M4 loading into the eFPGA RAM window (0x40018000+).
module initbram (input wire clk, input wire rst, input wire en, output reg [3:0] q);
  reg [7:0] m [0:511];
  integer k;
  initial begin
    for (k = 0; k < 512; k = k + 1)
      m[k] = (k * 3 + 5) & 8'hff;
  end
  reg [8:0] a;
  reg [7:0] rd;
  always @(posedge clk) begin
    if (rst) begin
      a <= 9'd0;
      q <= 4'd0;
    end else begin
      a <= a + 9'd1;
      q <= rd[3:0];
    end
    if (!rst && en) m[a ^ 9'd128] <= {4'd0, q} ^ a[7:0];
    rd <= m[a];
  end
endmodule

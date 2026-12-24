// EOS S3 WR42. Negative-edge clocked 512x8 block RAM (PB-RAM) whose clock is
// inverted in fabric before ram_map.v so posedge BRAM ports operate on negedge clk.
module negbram (input wire clk, input wire rst, input wire en, output reg [3:0] q);
  reg [7:0] m [0:511];
  reg [8:0] a;
  reg primed;
  reg [7:0] rd;
  wire [8:0] waddr = a ^ 9'd64;
  wire [7:0] wdata = primed ? (a[7:0] ^ {4'd0, q}) : (a[7:0] ^ 8'h5a);
  wire we = !rst && (!primed || en);
  always @(negedge clk) begin
    if (rst) begin
      a <= 9'd0;
      primed <= 1'b0;
      q <= 4'd0;
    end else begin
      a <= a + 9'd1;
      if (&a) primed <= 1'b1;
      q <= primed ? rd[3:0] : 4'd0;
    end
    if (we) m[waddr] <= wdata;
    rd <= m[a];
  end
endmodule

// EOS S3 PD64. Combinational 16x4 LUT ROM loaded via --extra $readmemh (--no-clock).
module lutrom (input wire [3:0] addr, output wire [3:0] data);
  reg [3:0] rom [0:15];
  initial $readmemh("lutrom.hex", rom);
  assign data = rom[addr];
endmodule

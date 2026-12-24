// QuickFeather (EOS S3 PU64). The clock and reset come from the SoC, so the
// Cortex-M4 firmware must enable FPGA clock C16 before anything moves. Older
// QORC examples call these macro ports Sys_Clk0 and Sys_Clk0_Rst.
module quickfeather (output wire red, output wire green, output wire blue);
  wire clk, rst;
  qlal4s3b_cell_macro soc (.Clk_C16(clk), .Clk_C16_Rst(rst));
  reg [23:0] n;
  always @(posedge clk or posedge rst)
    if (rst) n <= 24'd0;
    else n <= n + 24'd1;
  assign green = n[23];              // slow blink
  assign red   = n[7:0] < n[15:8];   // brightness ramp
  assign blue  = ^n;                 // depends on every counter bit
endmodule

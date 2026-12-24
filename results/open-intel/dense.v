// On EPM3032ATC44-10 all 28 non-JTAG macrocells are occupied.
module dense(input clk, input [11:0] a, output y, output [4:0] z, output q);
  reg [21:0] delay = 0;
  always @(posedge clk) delay <= {delay[20:0], a[11]};
  assign q = delay[21];
  assign y = |(a[5:0] & a[11:6]);
  assign z = a[4:0];
endmodule

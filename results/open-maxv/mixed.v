// Two clocks, both edges, clear and preset of both polarities, start values.
module mixed(input clk, slow, clear, set_n, d, output reg [3:0] rise,
             output reg [2:0] fall, output reg [2:0] ring, output one, zero, odd);
  initial ring = 3'b001;
  always @(posedge clk or posedge clear)
    if (clear) rise <= 4'b0000; else rise <= {rise[2:0], d ^ rise[3]};
  always @(negedge slow or negedge set_n)
    if (!set_n) fall <= 3'b111; else fall <= {fall[1:0], fall[2] ~^ d};
  always @(posedge clk) ring <= {ring[1:0], ring[2]};
  assign one = 1'b1, zero = 1'b0, odd = ^rise ^ ^fall ^ d;
endmodule

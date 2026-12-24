// SPDX-License-Identifier: MPL-2.0
// Designs of the comparison in README.md. Each module is built alone, with the same pins in both fitters.
module decoder(input [6:0] a, input cs, rw, output [3:0] sel, output oe, output reg [1:0] bank);
  assign sel = cs ? 4'b0001 << a[6:5] : 4'b0000;
  assign oe = cs & rw & ~&a[4:0];
  always @* case (a[4:2]) 0, 3: bank = a[1:0]; 1: bank = ~a[1:0]; 6: bank = {a[0], rw}; default: bank = a[6:5]; endcase
endmodule

module counter16(input clk, rst, en, up, load, input [3:0] d, output reg [15:0] q);
  initial q = 0;
  always @(posedge clk or posedge rst)
    if (rst) q <= 0; else if (load) q <= {4{d}}; else if (en) q <= up ? q + 1 : q - 1;
endmodule

module uart_tx(input clk, rst, start, input [7:0] data, output reg tx, output busy);
  reg [3:0] baud = 0, left = 0; reg [8:0] shift = 0;
  assign busy = left != 0;
  initial tx = 1;
  always @(posedge clk or posedge rst)
    if (rst) begin baud <= 0; left <= 0; tx <= 1; end
    else if (!busy) begin baud <= 0; tx <= 1; if (start) begin shift <= {1'b1, data}; left <= 10; tx <= 0; end end
    else begin baud <= baud + 1; if (&baud) begin tx <= shift[0]; shift <= {1'b1, shift[8:1]}; left <= left - 1; end end
endmodule

module pwm8(input clk, we, input [7:0] d, output reg out);
  reg [7:0] duty = 0, n = 0;
  initial out = 0;
  always @(posedge clk) begin n <= n + 1; if (we) duty <= d; out <= n < duty; end
endmodule

module bus_port(input clk, rst, cs, wr, input [1:0] a, inout [7:0] d, output reg [7:0] port, input [7:0] pin);
  reg [7:0] seen = 0, mask = 0;
  initial port = 0;
  wire [7:0] out = a[1] ? (a[0] ? mask : seen) : port;
  assign d = cs & ~wr ? out : 8'bz;
  always @(posedge clk or posedge rst)
    if (rst) begin port <= 0; mask <= 0; end
    else if (cs & wr) case (a) 0: port <= d; 3: mask <= d; default: ; endcase
  always @(posedge clk) seen <= pin ^ mask;
endmodule

module quadrature(input clk, a, b, output reg [7:0] n);
  reg [2:0] x = 0, y = 0;
  initial n = 0;
  always @(posedge clk) begin x <= {x[1:0], a}; y <= {y[1:0], b};
    if (x[1] ^ x[2] ^ y[1] ^ y[2]) n <= x[1] ^ y[2] ? n + 1 : n - 1; end
endmodule

module spi_slave(input clk, sck, cs_n, mosi, output miso, output reg [7:0] data, output reg ready);
  reg [2:0] s = 0; reg [2:0] n = 0; reg [7:0] r = 0;
  wire rise = s[1] & ~s[2];
  initial begin data = 0; ready = 0; end
  assign miso = cs_n ? 1'bz : r[7];
  always @(posedge clk) begin s <= {s[1:0], sck}; ready <= 0;
    if (cs_n) n <= 0; else if (rise) begin r <= {r[6:0], mosi}; n <= n + 1; if (&n) begin data <= {r[6:0], mosi}; ready <= 1; end end end
endmodule

module counter8(input clk, en, output reg [7:0] q);
  initial q = 0;
  always @(posedge clk) if (en) q <= q + 1;
endmodule

module shift8(input clk, load, si, input [7:0] d, output so);
  reg [7:0] r = 0;
  assign so = r[7];
  always @(posedge clk) r <= load ? d : {r[6:0], si};
endmodule

module lights(input clk, rst, go, output reg [2:0] car, output reg [1:0] walk);
  reg [2:0] n = 0;
  initial begin car = 0; walk = 0; end
  always @(posedge clk or posedge rst) if (rst) begin n <= 0; car <= 0; walk <= 0; end else begin
    if (n != 0 || go) n <= n + 1;
    car <= {n < 3, n == 3, n > 3}; walk <= {n > 4, n < 5}; end
endmodule

module compare8(input clk, input [7:0] a, b, output reg eq, output any);
  initial eq = 0;
  always @(posedge clk) eq <= a == b;
  assign any = |(a & b);
endmodule

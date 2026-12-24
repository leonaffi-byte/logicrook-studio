module top(input clk, input [3:0] switches, input [1:0] key, output reg [7:0] led = 0, output [3:0] gpio);
    always @(posedge clk) begin
        led[3:0] <= switches ^ led[3:0];
        led[5:4] <= key ^ led[5:4];
        led[6] <= ^switches ^ led[6];
        led[7] <= (key[0] & key[1]) ^ led[7];
    end
    assign gpio[0] = led[0] ^ switches[0];
    assign gpio[1] = led[1] ^ switches[1];
    assign gpio[2] = led[2] ^ key[0];
    assign gpio[3] = ~led[7];
endmodule

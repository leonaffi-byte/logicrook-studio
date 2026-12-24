module top(input clk, input [3:0] switches, input [1:0] key, input rx, output reg [7:0] led = 0, output [3:0] gpio);
    reg [1:0] g = 2'b00;
    always @(posedge clk) begin
        led[0] <= rx ^ switches[0] ^ led[0];
        led[3:1] <= switches[3:1] ^ led[3:1];
        led[5:4] <= key ^ led[5:4];
        led[6] <= ^switches ^ led[6];
        led[7] <= (key[0] & key[1]) ^ led[0];
        g <= {g[0], g[1] ^ rx ^ led[0]};
    end
    assign gpio[0] = rx ^ g[0];
    assign gpio[1] = g[1] ^ led[0];
    assign gpio[2] = g[0] & g[1];
    assign gpio[3] = ~g[1];
endmodule

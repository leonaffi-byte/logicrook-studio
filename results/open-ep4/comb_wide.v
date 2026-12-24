module top(input clk, input [3:0] switches, input [1:0] key, input rx, output [7:0] led, output [3:0] gpio);
    // Pure combinational (0-register) 7-input -> 12-output 3-LAB logic network.
    wire a0 = (switches[0] ^ switches[1]) & (key[0] | switches[2]);
    wire a1 = (switches[2] ^ switches[3]) | (key[1] & switches[0]);
    assign led[1] = switches[0] ^ key[0];
    assign led[2] = switches[1] ^ key[1];
    assign led[3] = switches[2] & switches[3];
    assign led[4] = switches[2] | switches[3];
    assign led[5] = ^switches;
    assign led[6] = switches[0] ^ switches[1] ^ key[0] ^ key[1];
    assign led[7] = (switches == 4'd0) | (switches == 4'd15);
    assign led[0] = a0 ^ a1 ^ rx;
    assign gpio[0] = rx ^ switches[0];
    assign gpio[1] = ~rx & switches[0];
    assign gpio[2] = rx | switches[1];
    assign gpio[3] = ~rx ^ switches[1];
endmodule

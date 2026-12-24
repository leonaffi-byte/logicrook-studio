module sw(input clk, input [3:0] switches, input [1:0] key, output [7:0] led);
    assign led[0] = switches[0] ^ key[0];
    assign led[1] = switches[1] & key[1];
    assign led[2] = switches[2] | switches[3];
    assign led[3] = ^switches;
    assign led[4] = switches[0];
    assign led[5] = ~key[1];
    assign led[6] = 1'b1;
    assign led[7] = 1'b0;
endmodule

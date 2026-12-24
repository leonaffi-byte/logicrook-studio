module sw(input clk, input [3:0] switches, input [1:0] key, output [7:0] led);
    reg [7:0] q = 0;
    always @(posedge clk) begin
        q[3:0] <= switches ^ q[3:0];
        q[5:4] <= key ^ switches[1:0];
        q[6] <= ^switches;
        q[7] <= key[0] & key[1];
    end
    assign led = ~q;
endmodule

module top(input clk, output reg [7:0] led = 0, output reg [3:0] gpio = 0);
    always @(posedge clk)
        {gpio, led} <= {gpio[2:0], led, ~(gpio[3] ^ led[7])};
endmodule

module top(input clk, input rx, output reg [7:0] led = 0, output reg [3:0] gpio = 0);
    always @(posedge clk) begin
        led <= {led[6:0], rx ^ gpio[3]};
        gpio <= {gpio[2:0], led[7] ^ rx};
    end
endmodule

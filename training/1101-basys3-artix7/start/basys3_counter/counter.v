// counter: Basys 3 binary LED counter (starter: 4 LEDs)
// Target: Digilent Basys 3 (XC7A35T CPG236) at 100 MHz
module counter #(
    parameter integer DIV_BITS = 23,
    parameter integer LEDS     = 4
) (
    input  wire            clk,
    output wire [LEDS-1:0] led
);
    // Power-on reset held for 16 clock cycles after configuration.
    reg [3:0] por_cnt = 4'd0;
    wire      rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    reg [DIV_BITS + LEDS - 1:0] count = 0;
    always @(posedge clk)
        if (rst) count <= 0;
        else     count <= count + 1'b1;

    assign led = count[DIV_BITS + LEDS - 1 -: LEDS];
endmodule

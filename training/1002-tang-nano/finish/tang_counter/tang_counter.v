// tang_counter: Binary counter
// Target: GW1NR-9C:GW1NR-LV9QN88PC6/I5 QFN88P at 27 MHz
// The board's LEDs are active-low, so the outputs are inverted.
module tang_counter #(
    parameter integer DIV_BITS = 21,  // first LED bit toggles every 2^DIV_BITS cycles
    parameter integer LEDS     = 6
) (
    input  wire       clk,
    output wire [5:0] led
);
    // Power-on reset: held for 16 clock cycles after configuration.
    reg  [3:0] por_cnt = 4'd0;
    wire       rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    reg [DIV_BITS + LEDS - 1:0] count = 0;
    always @(posedge clk)
        if (rst) count <= 0;
        else     count <= count + 1'b1;

    // The top LEDS bits of the counter are shown on the LEDs.
    assign led = ~count[DIV_BITS + LEDS - 1 -: LEDS];
endmodule

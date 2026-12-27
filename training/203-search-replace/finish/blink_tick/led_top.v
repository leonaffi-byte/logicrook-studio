module led_top (
    input  wire clk,
    input  wire rst,
    output wire led
);
    wire clk_tick;

    tick_gen #(.PERIOD(12)) u_tick (
        .clk       (clk),
        .rst       (rst),
        .clk_tick (clk_tick)
    );

    blink_core u_blink (
        .clk (clk),
        .rst (rst),
        .en  (clk_tick),
        .led (led)
    );
endmodule

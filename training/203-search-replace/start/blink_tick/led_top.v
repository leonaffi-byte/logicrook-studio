module led_top (
    input  wire clk,
    input  wire rst,
    output wire led
);
    wire step_tick;

    tick_gen #(.PERIOD(12)) u_tick (
        .clk       (clk),
        .rst       (rst),
        .step_tick (step_tick)
    );

    blink_core u_blink (
        .clk (clk),
        .rst (rst),
        .en  (step_tick),
        .led (led)
    );
endmodule

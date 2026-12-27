module uart_top (
    input  wire clk,
    input  wire rst,
    input  wire rx_in,
    output wire tx_out,
    output wire busy
);
    wire       baud_tick;
    wire [7:0] rx_data;
    wire       rx_valid;
    wire [7:0] tx_data;
    wire       tx_ready;

    baud_gen #(.DIVISOR(104)) u_baud (
        .clk       (clk),
        .rst       (rst),
        .baud_tick (baud_tick)
    );

    uart_rx u_rx (
        .clk       (clk),
        .rst       (rst),
        .baud_tick (baud_tick),
        .rx_in     (rx_in),
        .data_out  (rx_data),
        .valid     (rx_valid)
    );

    tx_buf u_buf (
        .clk      (clk),
        .rst      (rst),
        .in_valid (rx_valid),
        .in_data  (rx_data),
        .tx_busy  (busy),
        .out_send (tx_ready),
        .out_data (tx_data)
    );

    uart_tx u_tx (
        .clk       (clk),
        .rst       (rst),
        .baud_tick (baud_tick),
        .start     (tx_ready),
        .data_in   (tx_data),
        .tx_out    (tx_out),
        .busy      (busy)
    );
endmodule

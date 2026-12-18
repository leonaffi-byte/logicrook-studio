// A generated system as `demo`, with simulated devices at its pins when DEVICES is defined.
module c_top(input wire clk, input wire uart_rx, output wire uart_tx);
`ifdef DEVICES
    // Pins 0 to 2 come back at 4 to 6, and the first PWM output at 7.
    wire [7:0] gp;
    wire [2:0] fan;
    wire rx, tx, sck, mosi, miso, cs_n, scl, sda;
    assign gp[6:4]=gp[2:0], gp[7]=fan[0];
    pullup(scl);
    pullup(sda);
    pullup(miso);
    uart_device far(.clk(clk),.divider(16'd16),.answer(1'b1),.rx(tx),.tx(rx));
    spi_device flash(.clk(clk),.mode(2'd0),.sck(sck),.mosi(mosi),.cs_n(cs_n),.miso(miso));
    i2c_device sensor(.clk(clk),.stretch(16'd9),.stuck(1'b0),.scl(scl),.sda(sda));
    demo #(.CLKS_PER_BIT(8)) demo(.clk(clk),.uart_rx(uart_rx),.uart_tx(uart_tx),
        .gp_pins(gp),.ser_rx(rx),.ser_tx(tx),.mem_sck(sck),.mem_mosi(mosi),.mem_miso(miso),.mem_cs_n(cs_n),
        .bus_scl(scl),.bus_sda(sda),.fan_pins(fan));
`else
    demo #(.CLKS_PER_BIT(8)) demo(.clk(clk),.uart_rx(uart_rx),.uart_tx(uart_tx));
`endif
endmodule

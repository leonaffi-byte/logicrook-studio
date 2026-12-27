// SPI Mode 0 master controller: shifts MSB first on falling SCLK and samples MISO on rising SCLK with configurable clock divider
module spi_master #(
    parameter integer CLK_DIV = 4
) (
    input  wire       clk,
    input  wire       rst,
    input  wire       start,
    input  wire [7:0] tx_byte,
    output reg  [7:0] rx_byte,
    output reg        sclk,
    output reg        mosi,
    input  wire       miso,
    output reg        cs_n,
    output reg        busy
);
    reg [7:0] tx_shift;
    reg [7:0] rx_shift;
    reg [3:0] bit_cnt;
    reg [3:0] div_cnt;

    // Next-state helper: advance the shift register whenever the divider reaches CLK_DIV - 1 and the transfer is still active
    wire sample_edge = busy && (div_cnt == CLK_DIV - 1) && (sclk == 1'b0);
    wire shift_edge  = busy && (div_cnt == CLK_DIV - 1) && (sclk == 1'b1);

    always @(posedge clk) begin
        if (rst) begin
            cs_n     <= 1'b1;
            sclk     <= 1'b0;
            mosi     <= 1'b0;
            busy     <= 1'b0;
            bit_cnt  <= 4'd0;
            div_cnt  <= 4'd0;
            tx_shift <= 8'd0;
            rx_shift <= 8'd0;
            rx_byte  <= 8'd0;
        end else if (!busy && start) begin
            cs_n     <= 1'b0;
            sclk     <= 1'b0;
            busy     <= 1'b1;
            mosi     <= tx_byte[7];
            tx_shift <= {tx_byte[6:0], 1'b0};
            bit_cnt  <= 4'd8;
            div_cnt  <= 4'd0;
        end else if (busy) begin
            if (div_cnt == CLK_DIV - 1) begin
                div_cnt <= 4'd0;
                sclk    <= ~sclk;
                if (sample_edge) begin
                    rx_shift <= {rx_shift[6:0], miso};
                end else if (shift_edge) begin
                    if (bit_cnt == 4'd1) begin
                        busy    <= 1'b0;
                        cs_n    <= 1'b1;
                        rx_byte <= rx_shift;
                    end else begin
                        bit_cnt  <= bit_cnt - 4'd1;
                        mosi     <= tx_shift[7];
                        tx_shift <= {tx_shift[6:0], 1'b0};
                    end
                end
            end else begin
                div_cnt <= div_cnt + 4'd1;
            end
        end
    end
endmodule

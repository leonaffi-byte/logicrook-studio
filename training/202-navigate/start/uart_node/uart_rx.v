module uart_rx (
    input  wire       clk,
    input  wire       rst,
    input  wire       baud_tick,
    input  wire       rx_in,
    output reg  [7:0] data_out,
    output reg        valid
);
    reg       active;
    reg [3:0] bit_idx;
    reg [7:0] shift_reg;

    always @(posedge clk) begin
        valid <= 1'b0;
        if (rst) begin
            active    <= 1'b0;
            bit_idx   <= 4'd0;
            shift_reg <= 8'd0;
            data_out  <= 8'd0;
        end else if (!active && !rx_in) begin
            active  <= 1'b1;
            bit_idx <= 4'd8;
        end else if (active && baud_tick) begin
            shift_reg <= {rx_in, shift_reg[7:1]};
            if (bit_idx == 4'd1) begin
                data_out <= {rx_in, shift_reg[7:1]};
                valid    <= 1'b1;
                active   <= 1'b0;
            end else begin
                bit_idx <= bit_idx - 4'd1;
            end
        end
    end
endmodule

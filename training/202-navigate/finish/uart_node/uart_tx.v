module uart_tx (
    input  wire       clk,
    input  wire       rst,
    input  wire       baud_tick,
    input  wire       start,
    input  wire [7:0] data_in,
    output reg        tx_out,
    output reg        busy
);
    reg [9:0] shift_reg;
    reg [3:0] bit_idx;

    always @(posedge clk) begin
        if (rst) begin
            tx_out    <= 1'b1;
            busy      <= 1'b0;
            shift_reg <= 10'h3ff;
            bit_idx   <= 4'd0;
        end else if (!busy && start) begin
            // Start bit (0), 8 data bits, stop bit (1)
            shift_reg <= {1'b1, data_in, 1'b0};
            bit_idx   <= 4'd10;
            busy      <= 1'b1;
        end else if (busy && baud_tick) begin
            tx_out    <= shift_reg[0];
            shift_reg <= {1'b1, shift_reg[9:1]};
            if (bit_idx == 4'd1) begin
                busy    <= 1'b0;
                bit_idx <= 4'd0;
            end else begin
                bit_idx <= bit_idx - 4'd1;
            end
        end
    end
endmodule

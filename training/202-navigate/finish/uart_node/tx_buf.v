// One-byte holding buffer between receiver and transmitter
module tx_buf (
    input  wire       clk,
    input  wire       rst,
    input  wire       in_valid,
    input  wire [7:0] in_data,
    input  wire       tx_busy,
    output reg        out_send,
    output reg  [7:0] out_data
);
    reg       has_byte;
    reg [7:0] held;

    always @(posedge clk) begin
        out_send <= 1'b0;
        if (rst) begin
            has_byte <= 1'b0;
            held     <= 8'd0;
            out_data <= 8'd0;
        end else if (in_valid) begin
            has_byte <= 1'b1;
            held     <= in_data;
        end else if (has_byte && !tx_busy) begin
            out_data <= held;
            out_send <= 1'b1;
            has_byte <= 1'b0;
        end
    end
endmodule

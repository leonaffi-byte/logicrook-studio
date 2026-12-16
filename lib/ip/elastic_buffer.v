// One-entry ready/valid register. Output data remains stable during a stall.
module elastic_buffer(
    input wire clk,
    input wire rst,
    input wire [7:0] data_in,
    input wire in_valid,
    input wire out_ready,
    output wire in_ready,
    output reg [7:0] data_out,
    output reg out_valid
);
    assign in_ready = !out_valid || out_ready;
    always @(posedge clk) begin
        if (rst) begin
            data_out <= 0;
            out_valid <= 0;
        end else begin
            if (in_ready) begin
                out_valid <= in_valid;
                if (in_valid) data_out <= data_in;
            end
        end
    end
endmodule

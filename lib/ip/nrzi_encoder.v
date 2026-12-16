// NRZI line coding. Toggle on zero and hold on one at each enable.
module nrzi_encoder(
    input wire clk,
    input wire rst,
    input wire bit_in,
    input wire enable,
    output reg level
);
    always @(posedge clk) begin
        if (rst) begin
            level <= 0;
        end else begin
            if (enable && !bit_in) level <= !level;
        end
    end
endmodule

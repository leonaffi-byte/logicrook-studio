// Portable 16-bit CRC engine (no vendor primitives)
module crc_demo (
    input             clk,
    input             rst,
    input      [7:0]  din,
    output reg [15:0] crc
);
    integer i;
    reg [15:0] next_crc;

    always @(*) begin
        next_crc = crc ^ {din, 8'h00};
        for (i = 0; i < 8; i = i + 1) begin
            if (next_crc[15])
                next_crc = {next_crc[14:0], 1'b0} ^ 16'h1021;
            else
                next_crc = {next_crc[14:0], 1'b0};
        end
    end

    always @(posedge clk) begin
        if (rst)
            crc <= 16'hffff;
        else
            crc <= next_crc;
    end
endmodule

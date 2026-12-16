// CRC-8/SMBUS byte update. Seed 0x0. Final XOR 0x0.
module crc8(
    input wire [7:0] crc_in,
    input wire [7:0] data_in,
    output wire [7:0] crc_out
);
    reg [7:0] state;
    integer i;
    always @* begin
        state = crc_in ^ data_in;
        for (i=0; i<8; i=i+1)
            state = (state << 1) ^ (state[7] ? 8'h7 : 8'd0);
    end
    assign crc_out = state;
endmodule

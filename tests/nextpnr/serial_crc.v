// Four-pin serial CRC-32 with a reset, synchronous data input and serial output.
module serial_crc(input wire clk, input wire rst, input wire din, output wire dout);
    reg [31:0] crc = 32'hffffffff;
    wire feedback = crc[0] ^ din;
    always @(posedge clk)
        if (rst)
            crc <= 32'hffffffff;
        else
            crc <= (crc >> 1) ^ (32'hedb88320 & {32{feedback}});
    assign dout = crc[0];
endmodule

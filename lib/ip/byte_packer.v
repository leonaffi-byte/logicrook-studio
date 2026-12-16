// Pack pairs of valid input bytes into a little-endian word. No output backpressure.
module byte_packer(
    input wire clk,
    input wire rst,
    input wire [7:0] data_in,
    input wire valid_in,
    output reg [15:0] word_out,
    output reg valid_out
);
    reg [7:0] first;
    reg half;
    always @(posedge clk) begin
        if (rst) begin
            first <= 0;
            half <= 0;
            word_out <= 0;
            valid_out <= 0;
        end else begin
            valid_out <= valid_in && half;
            if (valid_in) begin
                half <= !half;
                if (half) word_out <= {data_in, first};
                else first <= data_in;
            end
        end
    end
endmodule

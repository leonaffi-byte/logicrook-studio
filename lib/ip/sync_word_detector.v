// Find overlapping big-endian 16-bit sync words in a valid byte stream.
module sync_word_detector(
    input wire clk,
    input wire rst,
    input wire [7:0] data_in,
    input wire valid,
    input wire [15:0] pattern,
    output reg match
);
    reg [7:0] previous;
    reg started;
    always @(posedge clk) begin
        if (rst) begin
            match <= 0;
            previous <= 0;
            started <= 0;
        end else begin
            match <= valid && started && {previous,data_in} == pattern;
            if (valid) begin
                previous <= data_in;
                started <= 1;
            end
        end
    end
endmodule

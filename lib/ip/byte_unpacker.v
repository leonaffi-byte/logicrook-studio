// Emit low byte then high byte on successive clocks. Load only when busy is low.
module byte_unpacker(
    input wire clk,
    input wire rst,
    input wire [15:0] word_in,
    input wire load,
    output reg [7:0] byte_out,
    output reg valid,
    output reg busy
);
    reg [7:0] upper;
    always @(posedge clk) begin
        if (rst) begin
            valid <= 0;
            busy <= 0;
            upper <= 0;
            byte_out <= 0;
        end else begin
            valid <= load || busy;
            busy <= 0;
            if (busy) byte_out <= upper;
            else if (load) begin
                byte_out <= word_in[7:0];
                upper <= word_in[15:8];
                busy <= 1;
            end
        end
    end
endmodule

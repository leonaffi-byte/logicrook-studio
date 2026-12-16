// Encode one bit per two half-bit enables. A one is a low-to-high transition.
module manchester_encoder(
    input wire clk,
    input wire rst,
    input wire bit_in,
    input wire enable,
    output reg line_out,
    output reg second_half
);
    reg saved;
    always @(posedge clk) begin
        if (rst) begin
            saved <= 0;
            line_out <= 0;
            second_half <= 0;
        end else begin
            if (enable) begin
                line_out <= second_half ? saved : ~bit_in;
                if (!second_half) saved <= bit_in;
                second_half <= ~second_half;
            end
        end
    end
endmodule

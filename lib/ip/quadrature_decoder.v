// Decode synchronized A/B encoder phases. Count all edges and flag two-bit jumps.
module quadrature_decoder(
    input wire clk,
    input wire rst,
    input wire [1:0] ab,
    output reg signed [15:0] position,
    output reg invalid
);
    reg [1:0] last;
    always @(posedge clk) begin
        if (rst) begin
            last <= 0;
            position <= 0;
            invalid <= 0;
        end else begin
            last <= ab;
            invalid <= &(ab ^ last);
            case ({last,ab})
                4'h1,4'h7,4'he,4'h8: position <= position + 1'b1;
                4'h2,4'hb,4'hd,4'h4: position <= position - 1'b1;
                default: position <= position;
            endcase
        end
    end
endmodule

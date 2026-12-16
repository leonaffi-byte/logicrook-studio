// Decode a hexadecimal nibble into active-low segments A through G, A at bit zero.
module seven_segment(
    input wire [3:0] digit,
    input wire blank,
    output wire [6:0] segments
);
    reg [6:0] pattern;
    always @* begin
        case (digit)
            4'h0: pattern = 7'h40;
            4'h1: pattern = 7'h79;
            4'h2: pattern = 7'h24;
            4'h3: pattern = 7'h30;
            4'h4: pattern = 7'h19;
            4'h5: pattern = 7'h12;
            4'h6: pattern = 7'h02;
            4'h7: pattern = 7'h78;
            4'h8: pattern = 7'h00;
            4'h9: pattern = 7'h10;
            4'ha: pattern = 7'h08;
            4'hb: pattern = 7'h03;
            4'hc: pattern = 7'h46;
            4'hd: pattern = 7'h21;
            4'he: pattern = 7'h06;
            4'hf: pattern = 7'h0e;
        endcase
    end
    assign segments = blank ? 7'h7f : pattern;
endmodule

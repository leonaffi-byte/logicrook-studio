// Scan four packed hexadecimal digits with active-low anodes. Add a segment decoder after digit.
module digit_scanner(
    input wire clk,
    input wire rst,
    input wire [15:0] digits,
    input wire advance,
    output reg [3:0] an,
    output reg [3:0] digit
);
    reg [1:0] selected;
    always @(posedge clk) begin
        if (rst) begin
            an <= 4'hf;
            selected <= 0;
            digit <= 0;
        end else begin
            an <= ~(4'b1 << selected);
            digit <= digits[selected*4 +: 4];
            if (advance) selected <= selected + 1'b1;
        end
    end
endmodule

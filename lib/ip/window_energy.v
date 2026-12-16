// Accumulate squares of signed samples over a window including the end strobe. Modulo 40 bits.
module window_energy(
    input wire clk,
    input wire rst,
    input wire signed [11:0] sample,
    input wire window_end,
    output reg [39:0] energy,
    output reg valid
);
    reg [39:0] total;
    wire [23:0] square = sample * sample;
    always @(posedge clk) begin
        if (rst) begin
            energy <= 0;
            total <= 0;
            valid <= 0;
        end else begin
            valid <= window_end;
            if (window_end) begin
                energy <= total + square;
                total <= 0;
            end else total <= total + square;
        end
    end
endmodule

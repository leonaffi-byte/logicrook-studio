// Report the length of a completed high pulse in clocks. Saturate at 65535.
module pulse_width(
    input wire clk,
    input wire rst,
    input wire level,
    output reg [15:0] width,
    output reg valid
);
    reg [15:0] age;
    always @(posedge clk) begin
        if (rst) begin
            width <= 0;
            valid <= 0;
            age <= 0;
        end else begin
            valid <= 0;
            if (level) begin
                if (!(&age)) age <= age + 1'b1;
            end else if (age != 0) begin
                width <= age;
                valid <= 1;
                age <= 0;
            end
        end
    end
endmodule

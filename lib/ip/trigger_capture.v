// Arm a single-shot probe. The first matching sample freezes until rearmed.
module trigger_capture(
    input wire clk,
    input wire rst,
    input wire arm,
    input wire [15:0] sample,
    input wire [15:0] pattern,
    input wire [15:0] mask,
    output reg [15:0] captured,
    output reg valid
);
    reg armed;
    always @(posedge clk) begin
        if (rst) begin
            armed <= 0;
            valid <= 0;
            captured <= 0;
        end else begin
            if (arm) begin
                armed <= 1;
                valid <= 0;
            end else if (armed && (((sample ^ pattern) & mask) == 0)) begin
                captured <= sample;
                valid <= 1;
                armed <= 0;
            end
        end
    end
endmodule

// Count synchronous strobes in each measurement window including its last clock.
module frequency_counter(
    input wire clk,
    input wire rst,
    input wire strobe,
    input wire window_end,
    output reg [31:0] events,
    output reg valid
);
    reg [31:0] total;
    always @(posedge clk) begin
        if (rst) begin
            total <= 0;
            events <= 0;
            valid <= 0;
        end else begin
            valid <= window_end;
            if (window_end) begin
                events <= total + strobe;
                total <= 0;
            end else total <= total + strobe;
        end
    end
endmodule

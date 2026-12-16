// Sticky event flag. New events take priority over acknowledgment.
module event_latch(
    input wire clk,
    input wire rst,
    input wire event_in,
    input wire ack,
    output reg pending
);
    always @(posedge clk) begin
        if (rst) begin
            pending <= 0;
        end else begin
            pending <= event_in | (pending & ~ack);
        end
    end
endmodule

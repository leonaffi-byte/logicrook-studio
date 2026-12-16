// Eight sticky interrupt causes with masking. New events win over clear. IRQ updates on the same edge as pending.
module irq_controller(
    input wire clk,
    input wire rst,
    input wire [7:0] events,
    input wire [7:0] mask,
    input wire [7:0] clear,
    output reg [7:0] pending,
    output reg irq
);
    wire [7:0] next_pending = (pending & ~clear) | events;
    always @(posedge clk) begin
        if (rst) begin
            pending <= 0;
            irq <= 0;
        end else begin
            pending <= next_pending;
            irq <= |(next_pending & mask);
        end
    end
endmodule

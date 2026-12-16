// One-clock rising and falling flags for a synchronous input.
module edge_events(
    input wire clk,
    input wire rst,
    input wire level,
    output reg rise,
    output reg fall
);
    reg last;
    always @(posedge clk) begin
        if (rst) begin
            last <= 0;
            rise <= 0;
            fall <= 0;
        end else begin
            rise <= level & ~last;
            fall <= ~level & last;
            last <= level;
        end
    end
endmodule

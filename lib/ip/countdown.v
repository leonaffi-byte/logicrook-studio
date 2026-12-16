// Load a countdown. Emit a one-clock pulse on the transition to zero.
module countdown(
    input wire clk,
    input wire rst,
    input wire load,
    input wire [15:0] delay,
    output reg [15:0] remaining,
    output reg done
);
    always @(posedge clk) begin
        if (rst) begin
            remaining <= 0;
            done <= 0;
        end else begin
            done <= !load && remaining == 1;
            if (load) remaining <= delay;
            else if (remaining != 0) remaining <= remaining - 1'b1;
        end
    end
endmodule

// Generate an initial press and repeated events after four held tick intervals. Use a debounced input.
module button_repeat(
    input wire clk,
    input wire rst,
    input wire pressed,
    input wire tick,
    output reg action
);
    reg held;
    reg [1:0] delay;
    always @(posedge clk) begin
        if (rst) begin
            held <= 0;
            action <= 0;
            delay <= 0;
        end else begin
            action <= 0;
            if (!pressed) begin
                held <= 0;
                delay <= 0;
            end else if (!held) begin
                held <= 1;
                action <= 1;
                delay <= 3;
            end else if (tick) begin
                if (delay == 0) action <= 1;
                else delay <= delay - 1'b1;
            end
        end
    end
endmodule

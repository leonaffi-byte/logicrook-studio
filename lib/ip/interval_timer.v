// Tick every period clocks while enabled. Zero disables and clears phase.
module interval_timer(
    input wire clk,
    input wire rst,
    input wire enable,
    input wire [15:0] period,
    output reg tick
);
    reg [15:0] count;
    always @(posedge clk) begin
        if (rst) begin
            count <= 0;
            tick <= 0;
        end else begin
            tick <= 0;
            if (!enable || period == 0) count <= 0;
            else if (count >= period - 1) begin
                count <= 0;
                tick <= 1;
            end else count <= count + 1'b1;
        end
    end
endmodule

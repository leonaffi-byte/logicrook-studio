// Fractional enable with average tick rate equal to clock times increment / 65536.
module fractional_tick(
    input wire clk,
    input wire rst,
    input wire [15:0] increment,
    output reg tick
);
    reg [15:0] phase;
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            tick <= 0;
        end else begin
            {tick, phase} <= {1'b0, phase} + increment;
        end
    end
endmodule

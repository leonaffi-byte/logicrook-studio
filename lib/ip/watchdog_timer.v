// Raise timeout after limit consecutive enabled clocks without a kick. Zero disables.
module watchdog_timer(
    input wire clk,
    input wire rst,
    input wire kick,
    input wire [15:0] limit,
    output reg timeout
);
    reg [15:0] age;
    always @(posedge clk) begin
        if (rst) begin
            age <= 0;
            timeout <= 0;
        end else begin
            if (kick || !limit) begin
                age <= 0;
                timeout <= 0;
            end else if (age >= limit - 1) timeout <= 1;
            else age <= age + 1'b1;
        end
    end
endmodule

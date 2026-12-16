// Raise an error on the fourth consecutive unanswered request. Drop request to rearm.
module bus_timeout(
    input wire clk,
    input wire rst,
    input wire request,
    input wire ack,
    output reg timeout
);
    reg [1:0] age;
    always @(posedge clk) begin
        if (rst) begin
            age <= 0;
            timeout <= 0;
        end else begin
            if (!request || ack) begin
                age <= 0;
                timeout <= 0;
            end else if (&age) timeout <= 1;
            else age <= age + 1'b1;
        end
    end
endmodule

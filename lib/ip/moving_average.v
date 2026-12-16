// Four-sample moving average with zero history on reset. Unsigned samples.
module moving_average(
    input wire clk,
    input wire rst,
    input wire [11:0] sample,
    output reg [11:0] average
);
    reg [35:0] history;
    wire [13:0] total = sample + history[11:0] + history[23:12] + history[35:24];
    always @(posedge clk) begin
        if (rst) begin
            history <= 0;
            average <= 0;
        end else begin
            history <= {history[23:0],sample};
            average <= total[13:2];
        end
    end
endmodule

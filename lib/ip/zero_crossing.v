// Flag positive and negative sign transitions. Zero counts as positive.
module zero_crossing(
    input wire clk,
    input wire rst,
    input wire signed [15:0] sample,
    output reg positive,
    output reg negative
);
    reg last_sign;
    always @(posedge clk) begin
        if (rst) begin
            positive <= 0;
            negative <= 0;
            last_sign <= 0;
        end else begin
            positive <= last_sign && !sample[15];
            negative <= !last_sign && sample[15];
            last_sign <= sample[15];
        end
    end
endmodule

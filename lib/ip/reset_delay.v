// Assert reset until the clock has been locked for four consecutive samples.
module reset_delay(
    input wire clk,
    input wire rst,
    input wire locked,
    output reg reset_out
);
    reg [2:0] stable;
    always @(posedge clk) begin
        if (rst) begin
            stable <= 0;
            reset_out <= 1;
        end else begin
            stable <= {stable[1:0], locked};
            reset_out <= !(locked && (&stable));
        end
    end
endmodule

module pwm_core (
    input  wire       clk,
    input  wire       rst,
    input  wire [3:0] duty,
    output reg        out
);
    reg [3:0] cnt;

    always @(posedge clk) begin
        if (rst) begin
            cnt <= 4'd0;
            out <= 1'b0;
        end else begin
            cnt <= cnt + 4'd1;
            out <= (cnt < duty);
        end
    end
endmodule

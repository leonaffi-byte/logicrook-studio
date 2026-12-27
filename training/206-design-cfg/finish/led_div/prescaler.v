module prescaler (
    input  wire clk,
    input  wire rst,
    output reg  tick
);
    reg [7:0] cnt;

    always @(posedge clk) begin
        if (rst) begin
            cnt  <= 8'd0;
            tick <= 1'b0;
        end else begin
            cnt  <= cnt + 8'd1;
            tick <= (cnt == 8'd255);
        end
    end
endmodule

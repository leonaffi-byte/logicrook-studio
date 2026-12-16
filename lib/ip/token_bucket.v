// Credit limiter. Each idle refill grants one credit up to 15. A simultaneous refill can pass a request.
module token_bucket(
    input wire clk,
    input wire rst,
    input wire request,
    input wire refill,
    output reg allow,
    output reg [3:0] credits
);
    always @(posedge clk) begin
        if (rst) begin
            allow <= 0;
            credits <= 0;
        end else begin
            allow <= request && (refill || credits != 0);
            if (request && !refill && credits != 0) credits <= credits - 1'b1;
            else if (refill && !request && !(&credits)) credits <= credits + 1'b1;
        end
    end
endmodule

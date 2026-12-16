// Restoring division in eight clocks. Start only when idle. Zero divisor raises error and done.
module unsigned_divider(
    input wire clk,
    input wire rst,
    input wire start,
    input wire [7:0] numerator,
    input wire [7:0] denominator,
    output reg [7:0] quotient,
    output reg [7:0] remainder,
    output reg busy,
    output reg done,
    output reg error
);
    reg [7:0] divisor;
    reg [2:0] rounds;
    wire [8:0] candidate = {remainder, quotient[7]};
    wire take = candidate >= divisor;
    always @(posedge clk) begin
        if (rst) begin
            quotient <= 0;
            remainder <= 0;
            busy <= 0;
            done <= 0;
            error <= 0;
            divisor <= 0;
            rounds <= 0;
        end else begin
            done <= 0;
            if (!busy && start) begin
                error <= denominator == 0;
                busy <= denominator != 0;
                done <= denominator == 0;
                divisor <= denominator;
                quotient <= numerator;
                remainder <= 0;
                rounds <= 7;
            end else if (busy) begin
                quotient <= {quotient[6:0], take};
                remainder <= take ? candidate - divisor : candidate;
                rounds <= rounds - 1'b1;
                if (!rounds) begin
                    busy <= 0;
                    done <= 1;
                end
            end
        end
    end
endmodule

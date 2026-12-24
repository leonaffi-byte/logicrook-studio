module top(input clk, a, b, en, output reg q, output y);
    reg state;
    always @(posedge clk) begin
        state <= (a & b) ^ state;
        q <= state ^ a;
    end
    assign y = en ? (q | b) : 1'bz;
endmodule

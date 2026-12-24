module top(input clk, input en, input rst, output led);
    reg [4:0] state;
    always @(posedge clk) begin
        if (rst) state <= 0;
        else if (en) state <= state + 1;
    end
    assign led = state[4];
endmodule

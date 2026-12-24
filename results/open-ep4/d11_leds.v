module top(input clk, input rx, output reg [7:0] led = 8'h00);
    always @(posedge clk) begin
        led <= {led[6:0], led[7] ^ led[3] ^ rx};
    end
endmodule

module top(input clk, input rx, output led);
    reg [3:0] sr = 4'b0000;
    always @(posedge clk) begin
        sr <= {sr[2:0], rx ^ sr[3]};
    end
    assign led = sr[3] ^ rx;
endmodule

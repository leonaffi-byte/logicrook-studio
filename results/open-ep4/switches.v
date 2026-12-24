module sw(input clk, input [3:0] switches, input [1:0] key, output reg [7:0] led = 0);
    reg [5:0] samples = 0;
    always @(posedge clk) begin
        samples <= {key, switches};
        led <= {^samples, ~^samples[3:0], samples};
    end
endmodule

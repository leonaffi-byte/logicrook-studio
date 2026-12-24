module sw(input clk, input [3:0] switches, input [1:0] key, output reg [7:0] led = 0);
    // Only switches[0] and key[0] are used; switches[3:1] and key[1] are declared unused inputs.
    always @(posedge clk) begin
        led <= {led[6:0], led[7] ^ switches[0] ^ key[0]};
    end
endmodule

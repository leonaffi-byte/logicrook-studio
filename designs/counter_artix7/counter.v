// Basys 3. The centre button clears the counter. The low LED toggles at ~3 Hz.
module counter(input wire clk, input wire rst, output wire [7:0] led);
    reg [1:0] reset_sync = 2'b11;
    reg [31:0] count = 0;
    always @(posedge clk) begin
        reset_sync <= {reset_sync[0], rst};
        count <= reset_sync[1] ? 0 : count + 1'b1;
    end
    assign led = count[31:24];
endmodule

// The 16-ball package has fewer than ten non-reserved pads.
// Retain the same 32-bit counter and reset synchronizer with one output.
module counter(input wire clk, input wire rst, output wire led);
    reg [1:0] reset_sync = 2'b11;
    reg [31:0] count = 0;
    always @(posedge clk) begin
        reset_sync <= {reset_sync[0], rst};
        count <= reset_sync[1] ? 0 : count + 1'b1;
    end
    assign led = count[31];
endmodule

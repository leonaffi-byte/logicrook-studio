// Synchronize a single level signal to the destination clock. Use a handshake or FIFO for a bus.
module sync_level (
    input wire clk, input wire level_in, output wire level_out
);
    (* ASYNC_REG = "TRUE" *) reg [1:0] stages = 0;
    always @(posedge clk)
        stages <= {stages[0], level_in};
    assign level_out = stages[1];
endmodule

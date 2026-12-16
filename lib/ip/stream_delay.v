// Delay bytes and their valid strobes by three register stages.
module stream_delay(
    input wire clk,
    input wire rst,
    input wire [7:0] sample,
    input wire valid_in,
    output reg [7:0] sample_out,
    output reg valid_out
);
    reg [15:0] data_pipe;
    reg [1:0] valid_pipe;
    always @(posedge clk) begin
        if (rst) begin
            data_pipe <= 0;
            valid_pipe <= 0;
            sample_out <= 0;
            valid_out <= 0;
        end else begin
            {sample_out,data_pipe} <= {data_pipe,sample};
            {valid_out,valid_pipe} <= {valid_pipe,valid_in};
        end
    end
endmodule

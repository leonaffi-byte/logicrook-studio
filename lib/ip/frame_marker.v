// Mark the end of each group of four accepted transfers.
module frame_marker(
    input wire clk,
    input wire rst,
    input wire accepted,
    output reg last
);
    reg [1:0] count;
    always @(posedge clk) begin
        if (rst) begin
            last <= 0;
            count <= 0;
        end else begin
            last <= accepted && (&count);
            if (accepted) count <= count + 1'b1;
        end
    end
endmodule

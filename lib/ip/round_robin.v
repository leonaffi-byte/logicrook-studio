// Four-client rotating priority. Each clock with requests consumes one grant.
module round_robin(
    input wire clk,
    input wire rst,
    input wire [3:0] req,
    output reg [3:0] grant
);
    reg [3:0] mask;
    wire [3:0] candidates = |(mask & req) ? (mask & req) : req;
    wire [3:0] chosen = candidates & -candidates;
    always @(posedge clk) begin
        if (rst) begin
            grant <= 0;
            mask <= 0;
        end else begin
            grant <= chosen;
            if (|chosen) mask <= (chosen << 1) | (chosen << 2) | (chosen << 3);
        end
    end
endmodule

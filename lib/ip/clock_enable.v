// Make a single-cycle tick without creating a second clock. Set DIVIDE to a positive integer.
module clock_enable #(parameter integer DIVIDE = 100000000) (
    input wire clk, input wire rst, output wire tick
);
    localparam WIDTH = DIVIDE > 1 ? $clog2(DIVIDE) : 1;
    reg [WIDTH-1:0] count = 0;
    assign tick = !rst && (count == DIVIDE-1);
    always @(posedge clk)
        if (rst || tick) count <= 0;
        else count <= count + 1'b1;
endmodule

// Expand RGB565 to RGB888 by replicating channel MSBs into low bits.
module rgb565_expand(
    input wire [15:0] pixel,
    output wire [7:0] red,
    output wire [7:0] green,
    output wire [7:0] blue
);
    assign red = {pixel[15:11], pixel[15:13]};
    assign green = {pixel[10:5], pixel[10:9]};
    assign blue = {pixel[4:0], pixel[4:2]};
endmodule

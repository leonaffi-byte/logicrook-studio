// 0 = colour bars, 1 = checkerboard
module video_demo #(
    parameter GRID_BG = 0
)(
    input  wire       clk,
    input  wire       rst,
    output wire [7:0] led,
    output wire       video_valid,
    output wire       video_sof,
    output wire [7:0] video_rgb
);
    reg [5:0] x, y, bx, by;
    reg       dx, dy;
    reg [7:0] frame;

    wire [5:0] sx = x + frame[6:1];
    wire [7:0] bars =
        (sx[5:3] == 3'd0) ? 8'hFF : (sx[5:3] == 3'd1) ? 8'hFC :
        (sx[5:3] == 3'd2) ? 8'h1F : (sx[5:3] == 3'd3) ? 8'h1C :
        (sx[5:3] == 3'd4) ? 8'hE3 : (sx[5:3] == 3'd5) ? 8'hE0 :
        (sx[5:3] == 3'd6) ? 8'h03 : 8'h49;
    wire [7:0] grid = (x[3] ^ y[3]) ? 8'h1B : 8'h02;
    wire in_box = (x >= bx) && (x < bx + 6'd14) && (y >= by) && (y < by + 6'd14);
    wire border = (x == bx) || (x == bx + 6'd13) || (y == by) || (y == by + 6'd13);

    assign video_valid = !rst;
    assign video_sof   = (x == 6'd0) && (y == 6'd0);
    assign video_rgb   = in_box ? (border ? 8'hFF : 8'hE0) : (GRID_BG ? grid : bars);
    assign led         = frame;

    always @(posedge clk) begin
        if (rst) begin
            x <= 0; y <= 0; frame <= 0;
            bx <= 6'd10; by <= 6'd8; dx <= 1'b0; dy <= 1'b0;
        end else if (x == 6'd63) begin
            x <= 0;
            if (y == 6'd47) begin
                y <= 0;
                frame <= frame + 8'd1;
                if (frame[0]) begin
                    if (!dx && bx >= 6'd49) dx <= 1'b1;
                    else if (dx && bx <= 6'd1) dx <= 1'b0;
                    bx <= dx ? bx - 6'd1 : bx + 6'd1;
                    if (!dy && by >= 6'd33) dy <= 1'b1;
                    else if (dy && by <= 6'd1) dy <= 1'b0;
                    by <= dy ? by - 6'd1 : by + 6'd1;
                end
            end else y <= y + 6'd1;
        end else x <= x + 6'd1;
    end
endmodule

// 640 by 480 raster. Supply a 25.175 MHz pixel clock. Sync pulses are active low.
module vga_timing(
    input wire clk,
    input wire rst,
    output reg [9:0] x,
    output reg [9:0] y,
    output reg hsync,
    output reg vsync,
    output reg visible
);
    wire [9:0] next_x = x == 799 ? 0 : x + 1'b1;
    wire [9:0] next_y = x != 799 ? y : y == 524 ? 0 : y + 1'b1;
    always @(posedge clk) begin
        if (rst) begin
            x <= 0;
            y <= 0;
            hsync <= 1;
            vsync <= 1;
            visible <= 1;
        end else begin
            x <= next_x;
            y <= next_y;
            hsync <= !(next_x >= 656 && next_x < 752);
            vsync <= !(next_y >= 490 && next_y < 492);
            visible <= next_x < 640 && next_y < 480;
        end
    end
endmodule

// SPDX-License-Identifier: ISC
// ISC License
//
// Copyright (c) 2026 the ice40opt contributors
//
// Permission to use, copy, modify, and/or distribute this software for any
// purpose with or without fee is hereby granted, provided that the above
// copyright notice and this permission notice appear in all copies.
//
// THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
// WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
// MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
// ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
// WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
// ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
// OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

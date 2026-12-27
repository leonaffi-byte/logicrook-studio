// fade: a wave of light over eight LEDs. The processor sees two registers:
//   0x0 speed     read and write. 0 stops the wave, 255 is the fastest
//   0x4 level     read. The brightness of LED 0, 0 to 255
// A change here needs a new build. The names and offsets for C are in system.json.
module fade(
    input wire clk,
    input wire rst,
    // The bus. Every block needs these ports, with these names and widths.
    input wire wb_cyc,
    input wire wb_stb,
    input wire wb_we,
    input wire [11:0] wb_adr,
    input wire [3:0] wb_sel,
    input wire [31:0] wb_dat_w,
    output reg [31:0] wb_dat_r,
    output reg wb_ack,
    // system.json connects this port to the LEDs of the board.
    output reg [7:0] leds
);
    reg [7:0] speed=0, level=0, tag=0;
    reg [26:0] position=0;
    // A LED is on while the ramp is below its brightness.
    reg [7:0] ramp=0;
    initial leds=0;

    // Brightness rises and falls once per turn. Each LED is an eighth of a turn behind the last.
    function [7:0] brightness(input [7:0] turn);
        brightness=turn[7] ? ~{turn[6:0],1'b1} : {turn[6:0],1'b0};
    endfunction

    // True for one clock per access. Answer within 256 clocks, or the program stops.
    wire access=wb_cyc && wb_stb && !wb_ack;
    integer i;
    always @(posedge clk) begin
        wb_ack <= access && !rst;
        case (wb_adr[11:2])
            0: wb_dat_r <= {24'd0,speed};
            1: wb_dat_r <= {24'd0,level};
            2: wb_dat_r <= {24'd0,tag};
            default: wb_dat_r <= 32'd0;
        endcase
        if (rst) begin speed <= 0; tag <= 0; end
        else if (access && wb_we && wb_sel[0]) begin
            if (wb_adr[11:2]==0) speed <= wb_dat_w[7:0];
            if (wb_adr[11:2]==2) tag <= wb_dat_w[7:0];
        end

        position <= position+{19'd0,speed};
        ramp <= ramp+1'b1;
        level <= brightness(position[26:19]);
        for (i=0;i<8;i=i+1) leds[i] <= ramp<brightness(position[26:19]-{i[2:0],5'd0});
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
